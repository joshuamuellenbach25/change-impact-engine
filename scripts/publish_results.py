"""Copy the checked results of a full study into the project: page data, document and charts.

  python scripts/publish_results.py RUN_FOLDER --host-proof FILE [--earlier RUN_FOLDER]
Refuses any bundle that does not pass verification. Private host details stay out.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks.fit import typical  # noqa: E402
from benchmarks.verify_bundle import verify  # noqa: E402
from impact.algorithms import STRATEGIES  # noqa: E402

EXAMPLES = ROOT / "src" / "impact" / "examples"
NAMES = {key: f"{key}  {module.NAME}" for key, module in STRATEGIES.items()}
NEWLINE = chr(10)


# --- Tables --------------------------------------------------------------------------------------
def span(item: dict | None) -> str:
    return f"{item['ratio']:.3f} ({item['low']:.3f} to {item['high']:.3f})" if item else "not run"


def column(key: str, text: str, number: bool = True) -> dict:
    return {"key": key, "text": text, "number": number}


STRATEGY_COLUMNS = [
    column("strategy", "Strategy", False), column("samples", "Workloads"),
    column("median_ms", "Median, ms"), column("p95_ms", "p95, ms"),
    column("full", "Ended in a full rebuild"), column("against_a", "Time against A"),
    column("against_b", "Time against B"), column("against_best", "Time against the better one"),
    column("regret_ms", "Median regret, ms"), column("errors", "Wrong answers")]


def strategy_rows(one: dict, two: dict) -> list[dict]:
    return [{"strategy": NAMES[s], "samples": one[s]["samples"], "median_ms": one[s]["median_ms"],
             "p95_ms": one[s]["p95_ms"], "full": f"{one[s]['chose_full']:.1%}",
             "against_a": span(two[s]["time_vs_A"]), "against_b": span(two[s]["time_vs_B"]),
             "against_best": span(two[s]["time_vs_better_of_both"]),
             "regret_ms": two[s]["regret_ms"]["median"], "errors": one[s]["errors"]}
            for s in "ABCDEF"]


def sections(summary: dict) -> list[dict]:
    speed, against = summary["strategies"], summary["comparison"]
    result = [{"title": title, "columns": STRATEGY_COLUMNS,
               "rows": strategy_rows(speed[key], against[key])}
              for title, key in (("Planned impact shares, all sizes", "fraction_workloads"),
                                 ("Streams of mixed edits", "edit_streams"))]
    result += [{"title": f"Planned impact shares, {int(size):,} records",
                "columns": STRATEGY_COLUMNS,
                "rows": strategy_rows(speed["by_size"][size], against["by_size"][size])}
               for size in speed["by_size"]]
    choices = []
    for s in "CDEF":
        item = against["fraction_workloads"][s]
        accuracy, switches = item.get("choice_accuracy"), item.get("switches")
        choices.append({
            "strategy": NAMES[s],
            "accuracy": f"{accuracy['share']:.1%} of {accuracy['samples']}" if accuracy else
            "no single choice",
            "held_out": span(against["held_out_topologies"][s]["time_vs_better_of_both"]),
            "large": span(against["large_fractions"][s]["time_vs_B"]),
            "switches": switches["count"] if switches else 0,
            "won": switches["faster_than_B"] if switches else 0})
    result.append({"title": "Planner decisions on planned impact shares", "columns": [
        column("strategy", "Strategy", False), column("accuracy", "Choice within 5% of the best"),
        column("held_out", "Unseen shapes: time against the better one"),
        column("large", "Half or more affected: time against B"),
        column("switches", "Dropped work and rebuilt"),
        column("won", "Of those, faster than B")], "rows": choices})
    result.append({"title": "Where full recomputation overtakes incremental work", "columns": [
        column("size", "Records"), column("topology", "Graph shape", False),
        column("crossover", "Share of records affected", False)],
        "rows": [{"size": f"{c['size']:,}", "topology": c["topology"],
                  "crossover": c["crossover"]} for c in summary["crossover"]]})
    series = summary["edit_series"]
    result.append({"title": "Twelve edits in a row, with and without loading the graph",
                   "columns": [column("strategy", "Strategy", False)] + [
                       column(f"{size}{kind}", f"{int(size):,} records{text}, ms")
                       for size in series for kind, text in (("e", ""), ("s", " with setup"))],
                   "rows": [{"strategy": NAMES[s], **{
                       key: value for size in series for key, value in (
                           (f"{size}e", series[size][s]["twelve_edits_ms"]),
                           (f"{size}s", series[size][s]["with_setup_ms"]))}} for s in "ABCDEF"]})
    result.append({"title": "One thing changed at a time", "columns": [
        column("name", "Changed", False), column("time", "Time ratio, planned shares"),
        column("small", "Time ratio, small edits"), column("nodes", "Records evaluated, ratio"),
        column("kept", "Meant to keep answers", False), column("wrong", "Wrong trials")],
        "rows": [{"name": name, "time": span(item["planned_shares"]),
                  "small": span(item["small_edits"]), "nodes": item["evaluated_ratio"],
                  "kept": "yes" if item["keeps_answers"] else "no",
                  "wrong": f"{item['wrong_trials']} of {item['trials']}"}
                 for name, item in summary["ablations"].items()]})
    result.append({"title": "Meaning, on the labeled cases", "columns": [
        column("name", "Method", False), column("correct", "Correct records"),
        column("missed", "Missed"), column("outdated", "Needless outdated"),
        column("review", "Needless review"), column("f1", "F1")],
        "rows": [{"name": name, "correct": f"{m['correct']} of {m['records']}",
                  "missed": m["missed_dependencies"], "outdated": m["unnecessary_invalidations"],
                  "review": m["unnecessary_reviews"], "f1": m["action_f1"]}
                 for name, m in summary["semantics"]["methods"].items()]})
    return result


# --- Real traces of strategy E ---------------------------------------------------------------------
def traces(run: Path) -> list[dict]:
    """The longest logged run that kept going and the longest one that switched."""
    found: dict[str, tuple] = {}
    for path in sorted((run / "blocks").glob("final-*.json")):
        rows = json.loads(path.read_text())["rows"]
        for row in rows:
            batches = row.get("trace_batches") or []
            if len(batches) < 2:
                continue
            kind = batches[-1]["decision"]
            if kind not in found or len(batches) > found[kind][0]:
                same = {r["strategy"]: r["total_ns"] for r in rows
                        if r["workload"] == row["workload"] and r["repeat"] == row["repeat"]}
                found[kind] = (len(batches), row, batches, same)
    return [{"title": f"{row['size']:,} records, {row['topology']}, "
                      f"{row['realized']:.2%} affected", "block": row["block"],
             "workload": row["workload"], "total_ms": row["total_ns"] / 1e6,
             "a_ms": same["A"] / 1e6, "b_ms": same["B"] / 1e6, "batches": batches}
            for _, row, batches, same in (found[kind] for kind in sorted(found))]


# --- Repeatability -------------------------------------------------------------------------------------
def repeat_rows(first: Path, second: Path) -> list[dict]:
    """The same trials in two runs: equal answers, and how much the times moved."""
    def load(run: Path) -> dict:
        rows = [row for path in sorted((run / "blocks").glob("final-*.json"))
                for row in json.loads(path.read_text())["rows"]]
        return {(row["block"], row["workload"], row["strategy"]): row for row in typical(rows)}
    one, two = load(first), load(second)
    if one.keys() != two.keys():
        raise SystemExit("the two runs do not hold the same trials")
    rows = []
    for s in "ABCDEF":
        pairs = [(one[key], two[key]) for key in one if key[2] == s]
        change = sorted(b["total_ns"] / a["total_ns"] for a, b in pairs)
        rows.append({"strategy": NAMES[s], "trials": len(pairs),
                     "same": sum(a["delta"] == b["delta"] for a, b in pairs),
                     "p5": round(change[len(change) // 20], 3),
                     "median": round(change[len(change) // 2], 3),
                     "p95": round(change[-1 - len(change) // 20], 3)})
    return rows


def markdown(section: dict) -> list[str]:
    columns = section["columns"]
    return [f"## {section['title']}", "", "| " + " | ".join(c["text"] for c in columns) + " |",
            "| " + " | ".join("---:" if c["number"] else "---" for c in columns) + " |",
            *("| " + " | ".join(str(row[c["key"]]) for c in columns) + " |"
              for row in section["rows"]), ""]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="ascii", newline=NEWLINE)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--host-proof", type=Path, required=True)
    parser.add_argument("--earlier", type=Path, help="an earlier run of the same plan")
    options = parser.parse_args()
    proof = json.loads(options.host_proof.read_text())
    for run in filter(None, (options.run, options.earlier)):
        found = verify(run.resolve(), "t40-full", proof, True)
        if found:
            raise SystemExit(f"{run.name} is not valid evidence: {found[:3]}")

    summary = json.loads((options.run / "report" / "summary.json").read_text())
    info = json.loads((options.run / "environment.json").read_text())
    tables = sections(summary)
    if options.earlier:
        tables.append({"title": "The same study run twice", "columns": [
            column("strategy", "Strategy", False), column("trials", "Workloads"),
            column("same", "Same answer in both"), column("p5", "Time ratio, 5th percentile"),
            column("median", "Median"), column("p95", "95th percentile")],
            "rows": repeat_rows(options.earlier, options.run)})
    accidents = summary["incidents"]
    notes = [f"{summary['completed_trials']:,} of {summary['planned_trials']:,} planned trials, "
             f"{summary['mismatches']} wrong answers, {summary['oracle_checks']:,} workloads also "
             "checked by the independent solver.",
             "Each workload was timed three times for each strategy. The repeat with the middle "
             f"time stands for it. {accidents['failed_attempts']} blocks failed and the "
             f"study was resumed {accidents['resumes']} times.",
             "One processor core of a shared server, synthetic graphs. A ratio below 1 is faster. "
             "Brackets hold 95 percent intervals over whole graphs."]
    title = f"Measured on {info['started'][:10]}, run {info['run_id'][:8]}"
    plain = [{k: v for k, v in row.items()} for row in tables[0]["rows"]]
    write(EXAMPLES / "benchmark.json", json.dumps(
        {"title": title, "notes": notes, "rows": plain, "sections": tables}, indent=1) + NEWLINE)
    write(EXAMPLES / "trace.json", json.dumps(
        {"note": "Real saved traces from the same run. Steps in the plot are thinned for long "
                 "runs.", "traces": traces(options.run)}) + NEWLINE)
    lines = ["# Measured results", "", f"{title}. Written by `scripts/publish_results.py` from a "
             "verified bundle, so do not edit it by hand.", "", *notes, ""]
    for chart in sorted((options.run / "report").glob("*.svg")):
        (ROOT / "docs" / "charts").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(chart, ROOT / "docs" / "charts" / chart.name)
        lines += [f"![{chart.stem}](charts/{chart.name})", ""]
    for section in tables:
        lines += markdown(section)
    write(ROOT / "docs" / "results.md", NEWLINE.join(lines))
    shutil.copyfile(options.run / "policy.json",
                    ROOT / "src" / "impact" / "optimizer" / "policy.json")
    print(f"published {title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
