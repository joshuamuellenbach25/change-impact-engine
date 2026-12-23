"""Command line.  impact BRACKET-001 A B  is short for  impact analyze BRACKET-001 A B."""

from __future__ import annotations

import argparse
import errno
import json
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

from . import demo, exports
from .adapters import ADAPTERS
from .algorithms import STRATEGIES
from .facts import RefusedTransaction
from .service import NotFound, Service

COMMANDS = ("demo", "analyze", "history", "explain", "graph", "matches", "benchmark", "serve",
            "verify", "mcp")
PROJECT = Path(__file__).resolve().parents[2]
BENCHMARK = Path(__file__).with_name("examples") / "benchmark.json"
CHANGE_COLUMNS = ["record", "before", "after", "why"]
NEWLINE = exports.NEWLINE


# --- Options -----------------------------------------------------------------------------------
def iso_date(text: str) -> str:
    return date.fromisoformat(text).isoformat()


def port_number(text: str) -> int:
    if not 0 <= int(text) <= 65535:
        raise ValueError(text)
    return int(text)


def shared_options() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--state", type=Path,
                        help="folder with saved state; without it a fresh demo runs in memory")
    shared.add_argument("--viewer", default="public",
                        help="access labels you hold, separated by commas (default: public)")
    shared.add_argument("--as-of", type=iso_date, metavar="DATE",
                        help="what was in force on this date")
    shared.add_argument("--known", type=iso_date, metavar="DATE",
                        help="using only what was known on this date")
    shared.add_argument("--source", choices=tuple(ADAPTERS), help="show one source only")
    shared.add_argument("--strategy", choices=tuple(STRATEGIES), default="E",
                        help="how to recompute (default: E); it never changes the answer")
    form = shared.add_mutually_exclusive_group()
    for name in ("json", "csv", "html"):
        form.add_argument(f"--{name}", dest="form", action="store_const", const=name)
    shared.add_argument("--output", type=Path, help="write to a new file")
    shared.add_argument("--show-paths", action="store_true", help="print evidence paths")
    shared.add_argument("--verbose", action="store_true", help="print how it was computed")
    return shared


def build_parser() -> argparse.ArgumentParser:
    shared = shared_options()
    parser = argparse.ArgumentParser(prog="impact", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        return commands.add_parser(name, help=help_text, description=help_text, parents=[shared])

    add("demo", "walk through the synthetic bracket story")
    item = add("analyze", "what follows when one revision replaces another")
    for name in ("record", "old", "new"):
        item.add_argument(name)
    add("history", "how the answer for one record moved as more became known; each row answers for "
        "its own date, or for the date given with --as-of").add_argument("record")
    add("explain", "why one record has its status").add_argument("record")
    item = add("graph", "records around one record")
    item.add_argument("record")
    item.add_argument("--depth", type=int, default=2, choices=range(1, 6))
    item = add("matches", "review uncertain identities")
    decision = item.add_mutually_exclusive_group()
    decision.add_argument("--confirm", nargs=2, metavar=("REF", "RECORD"))
    decision.add_argument("--reject", metavar="REF")
    item.add_argument("--note", default="", help="why; required for a decision")
    item = add("benchmark", "show the measured strategy comparison")
    item.add_argument("--run", type=Path, metavar="FOLDER",
                      help="run a small study on this computer (not benchmark evidence)")
    item = add("serve", "open the local web page")
    item.add_argument("--port", type=port_number, default=8765)
    add("verify", "run every local check (needs the project folder)")
    add("mcp", "answer read-only questions from an MCP client over standard input")
    return parser


# --- Output ----------------------------------------------------------------------------------------
def deliver(options, title: str, value, rows: list[dict], columns: list[str],
            extra: str = "") -> None:
    if options.form == "json":
        text = exports.as_json(value)
    elif options.form == "csv":
        text = exports.as_csv(rows)
    elif options.form == "html":
        text = exports.as_html(title, rows, "Synthetic demonstration data.")
    else:
        text = f"{title}{NEWLINE * 2}{exports.as_text(rows, columns)}{extra}"
    if options.output:
        exports.save(text, options.output)
        print(f"written to {options.output}")
    else:
        sys.stdout.write(text)


def path_lines(paths: list[list[dict]]) -> list[str]:
    return ["    " + " -> ".join(step["record"] for step in path) for path in paths]


def change_text(answer: dict, options) -> str:
    lines = []
    if options.show_paths:
        lines += ["", "Evidence paths"]
        for row in answer["changes"]:
            if row["paths"] and row["after"] != "STILL VALID":
                lines += [f"  {row['record']} ({row['after']})", *path_lines(row["paths"])]
    lines += ["", f"{answer['unchanged_records']} other records kept their decision."]
    if options.verbose:
        trace = answer["trace"]
        lines += [f"Strategy {answer['strategy']}: {' then '.join(trace['path'])}; "
                  f"{trace['nodes']} records evaluated; {answer['total_ms']} ms on this computer."]
        lines += [f"  batch {row['batch']}: done {row['done']}, waiting {row['frontier']}, "
                  f"finish {row['remaining_ns'] / 1e6:.2f} ms, restart "
                  f"{row['restart_ns'] / 1e6:.2f} ms, {row['decision']}"
                  for row in trace["batches"]]
    return NEWLINE.join(lines) + NEWLINE


def only_source(options, rows: list[dict]) -> list[dict]:
    if not options.source:
        return rows
    return [row for row in rows if row["record"].startswith(options.source + ":")]


def without_paths(rows: list[dict]) -> list[dict]:
    return [{key: value for key, value in row.items() if key != "paths"} for row in rows]


# --- Commands -----------------------------------------------------------------------------------------
def run_demo(options, service: Service) -> int:
    steps = []
    talk = options.form is None and not options.output
    if talk:
        print("Synthetic data. Bracket A has 40 mm hole spacing, bracket B has 45 mm." + NEWLINE)
        rows = only_source(options, service.records(service.view()))
        sys.stdout.write(exports.as_text(rows, ["record", "revision", "status", "why"]))
    while change := service.next_change():
        answer = service.run(demo.transaction_of(change), options.strategy, True)
        answer["changes"] = only_source(options, answer["changes"])
        steps.append({"date": change["known"], "title": change["title"], **answer})
        if talk:
            print(f"{NEWLINE}== {change['known']}: {change['title']}{NEWLINE}")
            shown = [row for row in answer["changes"] if row["status_changed"]]
            sys.stdout.write(exports.as_text(shown, CHANGE_COLUMNS) if shown else
                             "No status changed." + NEWLINE)
            sys.stdout.write(change_text(answer, options))
    if talk:
        if not steps:
            print("All demo changes are already in this state folder.")
        print("Next: impact BRACKET-001 A B --show-paths, or impact serve")
        return 0
    rows = [{"date": step["date"], "change": step["title"], **row}
            for step in steps for row in without_paths(step["changes"])]
    deliver(options, "Demo", steps, rows, CHANGE_COLUMNS)
    return 0


def run_analyze(options, service: Service) -> int:
    answer = service.analyze(options.record, options.old, options.new, options.strategy)
    answer["changes"] = only_source(options, answer["changes"])
    fields = ", ".join(f"{d['field']} {d['before']} to {d['after']}"
                       for d in answer["differences"]) or "no property differs"
    deliver(options, f"{answer['record']} {options.old} to {options.new} ({answer['kind']}): "
            f"{fields}", answer, without_paths(answer["changes"]), CHANGE_COLUMNS,
            change_text(answer, options))
    return 0


def run_history(options, service: Service) -> int:
    record = service.find(service.view(options.as_of, options.known), options.record)
    rows = service.history(record, None, options.as_of, options.known)
    deliver(options, f"History of {record}", rows, rows, ["known", "revision", "status", "why"])
    return 0


def run_explain(options, service: Service) -> int:
    view = service.view(options.as_of, options.known)
    answer = service.explanation(view, service.find(view, options.record),
                                 10 if options.show_paths else 1)
    rows = [{key: reason[key] for key in ("status", "rule", "field", "text", "next_action")}
            for reason in answer["reasons"]]
    extra = [""]
    if answer["paths"]:
        extra += ["Evidence paths" if options.show_paths else "Evidence path",
                  *path_lines(answer["paths"])]
    extra += [f"Next action: {answer['next_action']}", ""]
    deliver(options, f"{answer['record']} ({answer['title']}): {answer['status']}"
            f"{', unaffected' if answer['unaffected'] else ''}", answer, rows,
            ["status", "rule", "text"], NEWLINE.join(extra))
    return 0


def run_graph(options, service: Service) -> int:
    view = service.view(options.as_of, options.known)
    answer = service.graph(view, service.find(view, options.record), options.depth)
    rows = [{"from": edge["from"], "to": edge["to"], "type": edge["type"],
             "policy": edge["policy"],
             "fields": ", ".join(edge["fields"]) if edge["fields"] else "unknown"}
            for edge in answer["edges"]
            if not options.source or edge["to"].startswith(options.source + ":")]
    deliver(options, f"{len(answer['nodes'])} records around {answer['center']}", answer, rows,
            ["from", "to", "type", "policy", "fields"])
    return 0


def run_matches(options, service: Service) -> int:
    if options.confirm or options.reject:
        ref, record = options.confirm or (options.reject, None)
        if record:
            record = service.find(service.view(), record)
        answer = service.review(ref, "CONFIRMED" if record else "REJECTED", record, options.note,
                                options.strategy, options.known, keep=options.state is not None)
        note = "saved" if options.state else "not saved, because no --state folder was given"
        deliver(options, f"{ref}: decision {note}", answer, without_paths(answer["changes"]),
                CHANGE_COLUMNS, change_text(answer, options))
        return 0
    answer = service.matches(service.view(options.as_of, options.known), options.as_of,
                             options.known)
    rows = [{**row, "used_by": ", ".join(row["used_by"]), "suggestions": ", ".join(
        f"{s['record']} ({s['name_similarity']})" for s in row["suggestions"])}
            for row in answer["questions"]]
    deliver(options, "Identity matches. Suggestions are only similar names.", answer, rows,
            ["ref", "state", "record", "used_by", "suggestions"])
    return 0


def run_benchmark(options) -> int:
    if options.run:
        tool = PROJECT / "benchmarks" / "runner.py"
        if not tool.exists():
            raise NotFound("the benchmark tools are only in the project folder")
        folder = str(options.run.resolve())
        code = subprocess.call([sys.executable, str(tool), "--run-dir", folder])
        return code or subprocess.call(
            [sys.executable, str(tool.with_name("analyze.py")), folder])
    if not BENCHMARK.exists():
        raise NotFound("no measured results are bundled with this copy")
    saved = json.loads(BENCHMARK.read_text(encoding="ascii"))
    deliver(options, saved["title"], saved, saved["rows"], list(saved["rows"][0]))
    return 0


def run_verify() -> int:
    tool = PROJECT / "scripts" / "verify_all.py"
    if not tool.exists():
        raise NotFound("verify needs the project folder")
    return subprocess.call([sys.executable, str(tool)])


WITH_SERVICE = {"demo": run_demo, "analyze": run_analyze, "history": run_history,
                "explain": run_explain, "graph": run_graph, "matches": run_matches}


DATED = ("history", "explain", "graph", "matches")


def check_options(options) -> bool:
    """Refuse ignored dates and problems with the output file before any work.

    Returns True for a decision about an identity, which is the only answer that saves.
    """
    deciding = options.command == "matches" and bool(options.confirm or options.reject)
    ignored = ((options.as_of and (deciding or options.command not in DATED))
               or (options.known and options.command not in DATED))
    if ignored:
        raise ValueError(f"{options.command} does not use this date here. Use history or explain "
                         "to look at the past")
    if options.output and options.output.exists():
        raise FileExistsError(errno.EEXIST, "exists", str(options.output))
    if options.output and not options.output.absolute().parent.is_dir():
        raise ValueError(f"the folder {options.output.parent} does not exist")
    return deciding


def run_command(options) -> int:
    deciding = check_options(options)
    if options.command == "benchmark":
        return run_benchmark(options)
    if options.command == "verify":
        return run_verify()
    viewer = tuple(part.strip() for part in options.viewer.split(",") if part.strip())
    if options.command == "serve":
        from .web.server import serve
        return serve(options.state, viewer, options.port)
    if options.command == "mcp":
        from .mcp_server import serve_mcp
        return serve_mcp(options.state, viewer)
    service = Service(options.state, viewer, write=deciding or options.command == "demo")
    try:
        return WITH_SERVICE[options.command](options, service)
    finally:
        service.close()


def main(words: list[str] | None = None) -> int:
    words = list(sys.argv[1:] if words is None else words)
    if len(words) >= 3 and words[0] not in COMMANDS and not words[0].startswith("-"):
        words.insert(0, "analyze")
    options = build_parser().parse_args(words)
    try:
        return run_command(options)
    except FileExistsError as problem:
        print(f"error: {problem.filename} already exists and was not changed", file=sys.stderr)
    except sqlite3.Error as problem:
        print(f"error: the saved state cannot be used: {problem}", file=sys.stderr)
    except (NotFound, RefusedTransaction, ValueError, OSError) as problem:
        print(f"error: {problem}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
