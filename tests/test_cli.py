"""The command line: every command, every output form, and clear refusals."""

import csv
import io
import json

import pytest

from impact import cli
from impact.exports import as_csv, as_html


def run(capsys, *words):
    code = cli.main([str(word) for word in words])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_demo_tells_the_story(capsys):
    code, out, _ = run(capsys, "demo", "--show-paths", "--verbose")
    assert code == 0
    assert "hole_spacing_mm changed from 40 to 45" in out
    assert "The pinned revision A is now RETIRED" in out
    assert "No status changed" in out and "batch 0" in out


def test_shorthand_equals_analyze(capsys):
    _, long, _ = run(capsys, "analyze", "BRACKET-001", "A", "B", "--csv")
    _, short, _ = run(capsys, "BRACKET-001", "A", "B", "--csv")
    assert long == short and "engineering:ASSEMBLY-A" in long


@pytest.mark.parametrize("strategy", "ABCDEF")
def test_strategy_never_changes_the_answer(capsys, strategy):
    _, out, _ = run(capsys, "BRACKET-001", "A", "B", "--json", "--strategy", strategy)
    answer = json.loads(out)
    assert answer["differences"][0] == {"field": "hole_spacing_mm", "before": 40, "after": 45}
    assert sum(row["after"] == "OUTDATED" for row in answer["changes"]) == 5


def test_analyze_after_the_fact_and_wrong_steps(capsys, tmp_path):
    run(capsys, "demo", "--state", tmp_path)
    code, out, _ = run(capsys, "BRACKET-001", "A", "B", "--state", tmp_path)
    assert code == 0 and "already happened" in out and "engineering:ASSEMBLY-A" in out
    _, out, _ = run(capsys, "BRACKET-001", "B", "A", "--json", "--state", tmp_path)
    back = {row["record"]: row["after"] for row in json.loads(out)["changes"]}
    assert back["engineering:ASSEMBLY-A"] == "STILL VALID"      # what if A came back?
    assert run(capsys, "BRACKET-001", "A", "Z", "--state", tmp_path)[0] == 2


def test_state_is_kept_and_not_repeated(capsys, tmp_path):
    run(capsys, "demo", "--state", tmp_path)
    code, out, _ = run(capsys, "demo", "--state", tmp_path)
    assert code == 0 and "already in this state folder" in out


def test_history_and_past_views(capsys, tmp_path):
    run(capsys, "demo", "--state", tmp_path)
    _, out, _ = run(capsys, "history", "ASSEMBLY-B", "--json", "--state", tmp_path)
    assert [row["status"] for row in json.loads(out)] == ["STILL VALID", "STILL VALID", "OUTDATED"]
    _, out, _ = run(capsys, "explain", "ASSEMBLY-A", "--as-of", "2026-01-20", "--known",
                    "2026-01-20", "--state", tmp_path)
    assert "STILL VALID" in out and "45" not in out


def test_graph_and_source_scope(capsys):
    _, out, _ = run(capsys, "graph", "BRACKET-001", "--depth", 1, "--source", "manufacturing",
                    "--csv")
    rows = list(csv.DictReader(io.StringIO(out)))
    assert rows and all(row["to"].startswith("manufacturing:") for row in rows)


def test_matches_need_a_reason_and_are_kept(capsys, tmp_path):
    ref = "shop-code:BRKT 001?"
    code, _, error = run(capsys, "matches", "--confirm", ref, "BRACKET-001")
    assert code == 2 and "say why" in error
    code, out, _ = run(capsys, "matches", "--reject", ref, "--note", "Other supplier",
                       "--state", tmp_path)
    assert code == 0 and "decision saved" in out
    _, out, _ = run(capsys, "matches", "--json", "--state", tmp_path)
    answer = json.loads(out)
    assert [r["state"] for r in answer["history"] if r["ref"] == ref] == ["CANDIDATE", "REJECTED"]


def test_restricted_records_need_the_label(capsys):
    code, _, error = run(capsys, "explain", "PRICE-900")
    assert code == 2 and "no visible record" in error
    code, out, _ = run(capsys, "matches", "--json")
    assert "PRICE" not in out
    assert run(capsys, "explain", "PRICE-900", "--viewer", "public,restricted")[0] == 0


def test_output_never_replaces_a_file(capsys, tmp_path):
    target = tmp_path / "answer.html"
    assert run(capsys, "BRACKET-001", "A", "B", "--html", "--output", target)[0] == 0
    first = target.read_text()
    assert first.startswith("<!doctype html>") and "<script" not in first and "http" not in first
    code, _, error = run(capsys, "BRACKET-001", "A", "B", "--html", "--output", target)
    assert code == 2 and "already exists" in error and target.read_text() == first


def test_bad_input_gives_a_short_message(capsys):
    with pytest.raises(SystemExit):
        cli.main(["explain", "BRACKET-001", "--as-of", "yesterday"])
    assert run(capsys, "explain", "NOTHING-1")[0] == 2


def test_text_from_a_source_cannot_become_code():
    rows = [{"title": "=HYPERLINK(1)", "note": "<script>alert(1)</script>", "size": -4}]
    assert "'=HYPERLINK(1)" in as_csv(rows) and ",-4" in as_csv(rows)
    assert "<script" not in as_html("<b>", rows) and "<b>" not in as_html("<b>", rows)
