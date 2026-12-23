"""Turn raw block files into numbers, a CSV, charts and a report. Standard library only."""

from __future__ import annotations

import csv
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path
from statistics import fmean, median

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks import charts  # noqa: E402
from benchmarks.fit import typical  # noqa: E402
from benchmarks.semantics import evaluate_semantics  # noqa: E402

RESAMPLES = 1000
P99_MINIMUM = 1000
CSV_FIELDS = ("block", "phase", "size", "topology", "template", "seed", "workload", "kind",
              "target", "strategy", "variant", "repeat", "order", "utc", "load1", "records", "links",
              "total_ns", "apply_facts_ns", "decide_ns", "commit_ns", "planner_ns", "nodes",
              "edges", "seeds", "duplicates", "changed", "realized", "discarded", "choice",
              "fallback", "batches", "correct", "wrong_records", "delta")


# --- Loading ------------------------------------------------------------------------------------
def load_blocks(run: Path) -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted((run / "blocks").glob("*.json"))]


def write_csv(blocks: list[dict], path: Path) -> int:
    count = 0
    with path.open("w", newline="", encoding="ascii") as stream:
        writer = csv.DictWriter(stream, CSV_FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for block in blocks:
            if block["block"]["phase"] != "memory":
                writer.writerows(block["rows"])
                count += len(block["rows"])
    return count


# --- Statistics ------------------------------------------------------------------------------------
def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    place = share * (len(ordered) - 1)
    low = math.floor(place)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (place - low)


def group_interval(groups: dict[str, list[float]], seed: str) -> list[float]:
    """Bootstrap whole graphs, because trials on one graph are not independent."""
    pick = random.Random(seed)
    sums = [(sum(values), len(values)) for values in groups.values()]
    means = []
    for _ in range(RESAMPLES):
        drawn = pick.choices(sums, k=len(sums))
        means.append(sum(total for total, _ in drawn) / sum(count for _, count in drawn))
    return [percentile(means, 0.025), percentile(means, 0.975)]


def speed_ratio(logs: dict[str, list[float]], seed: str) -> dict:
    """Geometric mean of time ratios with a 95 percent interval over graphs."""
    everything = [value for values in logs.values() for value in values]
    low, high = group_interval(logs, seed)
    return {"ratio": round(math.exp(fmean(everything)), 4), "low": round(math.exp(low), 4),
            "high": round(math.exp(high), 4), "samples": len(everything), "graphs": len(logs)}


def milliseconds(value: float) -> float:
    return round(value / 1e6, 4)


# --- Section 1: each strategy on its own ---------------------------------------------------------------
def describe(raw: list[dict]) -> dict:
    """Times use one row per workload. Wrong answers, fallbacks and switches count each trial."""
    rows = typical(raw)
    times = [row["total_ns"] for row in rows]
    return {
        "samples": len(rows), "trials": len(raw), "median_ms": milliseconds(median(times)),
        "p95_ms": milliseconds(percentile(times, 0.95)),
        "p99_ms": milliseconds(percentile(times, 0.99)) if len(rows) >= P99_MINIMUM else None,
        "updates_per_second": round(len(rows) / (sum(times) / 1e9), 3),
        "median_decide_ms": milliseconds(median(row["decide_ns"] for row in rows)),
        "median_commit_ms": milliseconds(median(row["commit_ns"] for row in rows)),
        "median_planner_ms": milliseconds(median(row["planner_ns"] for row in rows)),
        "mean_nodes": round(fmean(row["nodes"] for row in rows), 1),
        "mean_edges": round(fmean(row["edges"] for row in rows), 1),
        "recomputed_share": round(fmean(row["nodes"] / row["records"] for row in rows), 4),
        "cache_reuse": round(fmean(max(0.0, 1 - row["nodes"] / row["records"])
                                   for row in rows), 4),
        "chose_full": round(fmean(row["path"][-1] == "full" for row in rows), 4),
        "switched": sum("switch" in row["path"] for row in raw),
        "fallbacks": sum(bool(row["fallback"]) for row in raw),
        "errors": sum(not row["correct"] for row in raw)}


# --- Section 2: planners against the better fixed policy --------------------------------------------------
def by_workload(rows: list[dict]) -> dict[tuple[str, str], dict[str, dict]]:
    found: dict[tuple[str, str], dict[str, dict]] = defaultdict(dict)
    for row in rows:
        found[row["block"], row["workload"]][row["strategy"]] = row
    return found


def compare(rows: list[dict], band: float) -> dict:
    result = {}
    grouped = by_workload(rows)
    for strategy in "ABCDEF":
        regrets, right, switched = [], [], []
        logs: dict[str, dict[str, list[float]]] = {
            name: defaultdict(list) for name in ("A", "B", "best")}
        for (block, _), both in grouped.items():
            mine = both[strategy]["total_ns"]
            a, b = both["A"]["total_ns"], both["B"]["total_ns"]
            regrets.append(mine - min(a, b))
            for name, other in (("A", a), ("B", b), ("best", min(a, b))):
                logs[name][block].append(math.log(mine / other))
            choice = both[strategy]["choice"]
            if choice:
                right.append({"A": a, "B": b}[choice] <= (1 + band) * min(a, b))
            if "switch" in both[strategy]["path"]:
                switched.append((mine - a, mine - b))
        result[strategy] = {
            "regret_ms": {"median": milliseconds(median(regrets)),
                          "mean": milliseconds(fmean(regrets)),
                          "p95": milliseconds(percentile(regrets, 0.95)),
                          "smallest": milliseconds(min(regrets)),
                          "largest": milliseconds(max(regrets)),
                          "negative_samples": sum(value < 0 for value in regrets)},
            "time_vs_A": speed_ratio(logs["A"], strategy + "A"),
            "time_vs_B": speed_ratio(logs["B"], strategy + "B"),
            "time_vs_better_of_both": speed_ratio(logs["best"], strategy + "best")}
        if strategy in "CDF":
            result[strategy]["choice_accuracy"] = {
                "share": round(fmean(right), 4), "samples": len(right), "tie_band": band}
        if strategy in "DE":
            result[strategy]["switches"] = {
                "count": len(switched),
                "median_ms_against_A": milliseconds(median(s[0] for s in switched))
                if switched else None,
                "median_ms_against_B": milliseconds(median(s[1] for s in switched))
                if switched else None,
                "faster_than_B": sum(s[1] < 0 for s in switched)}
    return result


# --- Section 3: where does A overtake B? -------------------------------------------------------------------
def crossover(rows: list[dict]) -> list[dict]:
    """Per size and topology: B over A by fraction, with an interval over graphs."""
    cells: dict[tuple, dict[float, dict[str, list[float]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(list)))
    realized: dict[tuple, list[float]] = defaultdict(list)
    for (block, _), both in by_workload(rows).items():
        row = both["B"]
        key = (row["size"], row["topology"])
        cells[key][row["target"]][block].append(
            math.log(both["B"]["total_ns"] / both["A"]["total_ns"]))
        realized[(*key, row["target"])].append(row["realized"])
    result = []
    for (size, topology), fractions in sorted(cells.items()):
        points = []
        for target in sorted(fractions):
            point = speed_ratio(fractions[target], f"{size}{topology}{target}")
            point.update(target=target, realized=round(fmean(realized[size, topology, target]), 6))
            points.append(point)
        faster = [p["target"] for p in points if p["high"] < 1]
        slower = [p["target"] for p in points if p["low"] > 1]
        if slower and faster and max(faster) < min(slower):
            finding = f"between {max(faster):.2%} and {min(slower):.2%}"
        elif slower and not faster:
            finding = f"incremental never clearly faster; full clearly faster at {min(slower):.2%}"
        elif slower:
            finding = f"unstable; full recomputation clearly faster at {min(slower):.2%}"
        else:
            finding = "none observed"
        result.append({"size": size, "topology": topology, "points": points,
                       "crossover": finding})
    return result


# --- Section 4: ablations, memory, setup -------------------------------------------------------------------------
BASELINES = {
    "A frozen heap": "A full features", "B frozen heap": "B full features",
    "B no reverse index": "B full features", "B no cached reuse": "B full features",
    "B no field filter": "B full features", "D no probe reuse": "D full features",
    "E no switching": "E full features", "B no revision awareness": "B correct rules",
    "B no mapping resolution": "B correct rules", "B no authority checks": "B correct rules",
    "B no old edges": "B correct rules"}
WEAKENED = ("B no revision awareness", "B no mapping resolution", "B no authority checks",
            "B no old edges")


def ablations(raw: list[dict]) -> dict:
    """Paired ratios, apart for planned shares and for small edits, because they differ a lot."""
    cells = {(row["block"], row["workload"], row["variant"]): row for row in typical(raw)}
    result = {}
    for name, base in BASELINES.items():
        logs: dict[str, dict[str, list[float]]] = {
            "all": defaultdict(list), "planned": defaultdict(list), "small": defaultdict(list)}
        nodes = base_nodes = 0
        for (block, workload, variant), row in cells.items():
            if variant != name:
                continue
            other = cells[block, workload, base]
            ratio = math.log(row["total_ns"] / other["total_ns"])
            logs["all"][block].append(ratio)
            logs["planned" if workload.startswith("fraction") else "small"][block].append(ratio)
            nodes, base_nodes = nodes + row["nodes"], base_nodes + other["nodes"]
        mine = [row for row in raw if row["variant"] == name]
        result[name] = {
            "compared_with": base, "keeps_answers": name not in WEAKENED,
            "time_ratio": speed_ratio(logs["all"], name),
            "planned_shares": speed_ratio(logs["planned"], name) if logs["planned"] else None,
            "small_edits": speed_ratio(logs["small"], name) if logs["small"] else None,
            "evaluated_ratio": round(nodes / max(1, base_nodes), 3), "trials": len(mine),
            "wrong_trials": sum(not row["correct"] for row in mine),
            "wrong_records": sum(row.get("wrong_records", 0) for row in mine)}
    return result


def memory_use(rows: list[dict]) -> dict:
    found: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        found[str(row["target"])][row["strategy"]].append(row["peak_bytes"])
    return {target: {s: round(fmean(values) / 1e6, 3) for s, values in sorted(items.items())}
            for target, items in found.items()}


def setup_costs(blocks: list[dict]) -> dict:
    result = {}
    for size in sorted({block["block"]["size"] for block in blocks}):
        chosen = [b for b in blocks if b["block"]["size"] == size
                  and b["block"]["phase"] == "final"]
        if not chosen:
            continue
        result[str(size)] = {
            **{f"{name}_ms": milliseconds(median(b["setup_ns"][name] for b in chosen))
               for name in ("load_and_index", "materialize", "save")},
            "full_export_ms": milliseconds(median(b["export_ns"] for b in chosen)),
            "process_peak_memory_mb": round(max(b["peak_memory_kb"] for b in chosen) / 1024, 1),
            "database_mb": round(median(b["database_bytes"] for b in chosen) / 1e6, 2),
            "median_links": median(b["links"] for b in chosen), "graphs": len(chosen)}
    return result


def amortized(rows: list[dict], setups: dict) -> dict:
    """One series of twelve edits: the edits alone, and together with loading the graph once."""
    totals: dict[tuple, int] = defaultdict(int)
    for row in typical(rows):
        totals[row["size"], row["block"], row["strategy"]] += row["total_ns"]
    result: dict[str, dict] = {}
    for size, setup in setups.items():
        once = sum(setup[f"{name}_ms"] for name in ("load_and_index", "materialize", "save"))
        result[size] = {}
        for s in "ABCDEF":
            edits = milliseconds(median(value for (n, _, name), value in totals.items()
                                        if str(n) == size and name == s))
            result[size][s] = {"twelve_edits_ms": edits, "with_setup_ms": round(once + edits, 4)}
    return result


def incidents(run: Path, blocks: list[dict]) -> dict:
    """Failed attempts stay visible, although a later attempt replaced them."""
    log = [json.loads(line) for line in (run / "attempts.jsonl").read_text().splitlines()]
    failed = [entry for entry in log if entry["problem"]]
    waits = [json.loads(line)["waited_s"] for line in
             (run / "resources.jsonl").read_text().splitlines()] \
        if (run / "resources.jsonl").exists() else []
    return {"block_attempts": sum(entry["block"] != "resume" for entry in log),
            "blocks": len(blocks), "failed_attempts": len(failed),
            "failures": [{"block": entry["block"], "problem": entry["problem"]}
                         for entry in failed],
            "resumes": sum(entry["block"] == "resume" for entry in log),
            "waited_for_host_s": 30 * sum(wait > 0 for wait in waits)}


# --- Everything together ----------------------------------------------------------------------------------------------
def summarize(run: Path) -> dict:
    plan = json.loads((run / "plan.json").read_text())
    blocks = load_blocks(run)
    rows = [row for block in blocks for row in block["rows"]]
    final = [row for row in rows if row["phase"] == "final"]
    fractions = [row for row in final if row["workload"].startswith("fraction")]
    streams = [row for row in final if row["workload"].startswith("stream")]
    held = plan["held_out_topologies"]
    band = plan["tie_band"]
    setups = setup_costs(blocks)
    fit = json.loads((run / "fit.json").read_text())
    f_rows = [row for row in final if row["strategy"] == "F"]
    pairs = by_workload(typical(final))
    errors = [abs(math.log(row["predictions"][f"{s}_ns"]
                           / pairs[row["block"], row["workload"]][s]["total_ns"]))
              for row in typical(f_rows) if row["predictions"] for s in "AB"]
    one_each = typical(fractions)
    sizes = sorted({row["size"] for row in final})
    return {
        "profile": plan["profile"], "plan_sha256": plan["sha256"],
        "planned_trials": plan["final_fraction_trials"] + plan["final_stream_trials"],
        "completed_trials": len(final), "mismatches": sum(not row["correct"] for row in final),
        "trials_in_all_phases": len(rows),
        "oracle_checks": sum(block["oracle_checks"] for block in blocks),
        "incidents": incidents(run, blocks),
        "strategies": {
            "fraction_workloads": {s: describe([r for r in fractions if r["strategy"] == s])
                                   for s in "ABCDEF"},
            "edit_streams": {s: describe([r for r in streams if r["strategy"] == s])
                             for s in "ABCDEF"},
            "by_size": {str(n): {s: describe([r for r in fractions if r["strategy"] == s
                                              and r["size"] == n]) for s in "ABCDEF"}
                        for n in sizes}},
        "comparison": {
            "fraction_workloads": compare(one_each, band),
            "edit_streams": compare(typical(streams), band),
            "by_size": {str(n): compare([r for r in one_each if r["size"] == n], band)
                        for n in sizes},
            "held_out_topologies": compare([r for r in one_each if r["topology"] in held], band),
            "large_fractions": compare([r for r in one_each if r["target"] >= 0.5], band)},
        "crossover": crossover(one_each),
        "ablations": ablations([row for row in rows if row["phase"] == "ablation"]),
        "extra_memory_mb": memory_use([row for row in rows if row["phase"] == "memory"]),
        "setup": setups, "edit_series": amortized(streams, setups),
        "learned_model": {"kind": fit["chosen_model"], "validation": fit["model_scores"],
                          "final_mean_absolute_log_error": round(fmean(errors), 4)
                          if errors else None,
                          "final_predictions": len(errors), "coverage":
                          round(fmean(not row["fallback"] for row in f_rows), 4)},
        "semantics": evaluate_semantics()}


def span(item: dict | None) -> str:
    return f"{item['ratio']:.3f} ({item['low']:.3f} to {item['high']:.3f})" if item else "not run"


def report_text(run: Path, summary: dict) -> str:
    info = json.loads((run / "environment.json").read_text())
    fit = json.loads((run / "fit.json").read_text())
    pilot = json.loads((run / "pilot.json").read_text())
    lines = ["# Benchmark report", "",
             "Every number comes from `summary.json`, built from the files in `blocks/`.", "",
             f"- Profile `{summary['profile']}`, run `{info['run_id']}`, started {info['started']}",
             f"- Trials: {summary['completed_trials']} of {summary['planned_trials']} planned",
             f"- Wrong or different answers: {summary['mismatches']}",
             f"- Workloads checked by the independent oracle: {summary['oracle_checks']}",
             f"- Failed block attempts: {summary['incidents']['failed_attempts']}, "
             f"resumed {summary['incidents']['resumes']} times",
             f"- Million-record tier: {pilot['decision']}", "",
             "Each workload is timed several times for each strategy. The repeat with the middle "
             "time stands for it, so Samples counts workloads.", ""]
    for title, key in (("Planned impact shares", "fraction_workloads"),
                       ("Mixed edit streams", "edit_streams")):
        lines += [f"## {title}", "",
                  "| Strategy | Samples | Median ms | p95 ms | Chose full | Time vs A | Time vs B "
                  "| Time vs better one | Median regret ms | Errors |",
                  "| --- | ---: | ---: | ---: | ---: | --- | --- | --- | ---: | ---: |"]
        for s in "ABCDEF":
            one, two = summary["strategies"][key][s], summary["comparison"][key][s]
            cells = ["{ratio:.3f} ({low:.3f} to {high:.3f})".format(**two[name]) for name in
                     ("time_vs_A", "time_vs_B", "time_vs_better_of_both")]
            lines.append(f"| {s} | {one['samples']} | {one['median_ms']} | {one['p95_ms']} | "
                         f"{one['chose_full']:.1%} | {cells[0]} | {cells[1]} | {cells[2]} | "
                         f"{two['regret_ms']['median']} | {one['errors']} |")
        lines += ["", "Ratios are geometric means. Below 1 is faster. Brackets hold 95 percent "
                  "intervals over whole graphs.", ""]
    lines += ["## Crossover between B and A", "", "| Records | Topology | A clearly overtakes B |",
              "| ---: | --- | --- |"]
    lines += [f"| {item['size']} | {item['topology']} | {item['crossover']} |"
              for item in summary["crossover"]]
    lines += ["", "## Ablations", "",
              "| Changed | Time, planned shares | Time, small edits | Records evaluated | "
              "Answers kept by design | Wrong trials |",
              "| --- | --- | --- | ---: | --- | ---: |"]
    lines += [f"| {name} | {span(item['planned_shares'])} | {span(item['small_edits'])} | "
              f"{item['evaluated_ratio']} | {'yes' if item['keeps_answers'] else 'no'} | "
              f"{item['wrong_trials']} of {item['trials']} |"
              for name, item in summary["ablations"].items()]
    lines += ["", "## Meaning, on the labeled cases", "",
              "| Method | Correct records | Missed | Needless outdated | Needless review | F1 |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    lines += [f"| {name} | {item['correct']} of {item['records']} | {item['missed_dependencies']} "
              f"| {item['unnecessary_invalidations']} | {item['unnecessary_reviews']} | "
              f"{item['action_f1']} |" for name, item in summary["semantics"]["methods"].items()]
    lines += ["", "## Frozen policy", "", f"Chosen on validation data at {fit['frozen']}: "
              f"threshold {fit['chosen_threshold']}, settings {json.dumps(fit['chosen'])}, "
              f"model {fit['chosen_model']}.", ""]
    return "\n".join(lines)


def analyze(run: Path, output: Path | None = None) -> dict:
    output = output or run / "report"
    output.mkdir(exist_ok=True)
    write_csv(load_blocks(run), output / "trials.csv")
    summary = json.loads(json.dumps(summarize(run)))
    (output / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n",
                                         encoding="ascii", newline="\n")
    (output / "report.md").write_text(report_text(run, summary), encoding="ascii", newline="\n")
    for name, text in charts.draw_all(summary).items():
        (output / f"{name}.svg").write_text(text, encoding="ascii", newline="\n")
    return summary


if __name__ == "__main__":
    if len(sys.argv) != 2 or not (Path(sys.argv[1]) / "finished.json").is_file():
        sys.exit("usage: python benchmarks/analyze.py FOLDER, where FOLDER holds a finished study")
    analyze(Path(sys.argv[1]).resolve())
    print(f"report written to {Path(sys.argv[1]) / 'report'}")
