"""The study runner and the bundle checker. Every kind of bad evidence must be refused.

One small study is made for the whole file. It is test data, never a benchmark result.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from benchmarks import runner
from benchmarks.analyze import analyze
from benchmarks.plan import make_plan, split_overlap
from benchmarks.verify_bundle import verify

ROOT = Path(__file__).resolve().parents[1]
PROOF = {"key": "ab" * 32, "cpu_model": runner.first_line("/proc/cpuinfo", "model name")}


@pytest.fixture(scope="module")
def good(tmp_path_factory):
    run = tmp_path_factory.mktemp("study") / "run"
    runner.execute("smoke", run, PROOF, False)
    analyze(run)
    runner.seal(run, PROOF)
    return run


@pytest.fixture
def bundle(good, tmp_path):
    return Path(shutil.copytree(good, tmp_path / "run"))


def problems(run, proof=PROOF, reseal=True):
    """Check a bundle. Resealing models someone who also fixed the checksum list."""
    if reseal:
        runner.seal(run, proof)
    return " | ".join(verify(run, "smoke", proof, need_host=True))


def edit(path, change):
    value = json.loads(path.read_text())
    change(value)
    path.write_text(json.dumps(value))


def final_block(run):
    return sorted((run / "blocks").glob("final-*.json"))[0]


# --- The good case ---------------------------------------------------------------------------------
def test_good_bundle_is_clean(bundle):
    assert problems(bundle, reseal=False) == ""


def test_report_can_be_rebuilt_byte_for_byte(bundle):
    before = {p.name: p.read_bytes() for p in (bundle / "report").iterdir()}
    shutil.rmtree(bundle / "report")
    analyze(bundle)
    assert {p.name: p.read_bytes() for p in (bundle / "report").iterdir()} == before


# --- Bad evidence ---------------------------------------------------------------------------------------
def test_missing_cell(bundle):
    edit(final_block(bundle), lambda b: b["rows"].pop())
    assert "required trials missing" in problems(bundle)


def test_missing_block(bundle):
    final_block(bundle).unlink()
    assert "required trials missing" in problems(bundle)


def test_duplicate_trial(bundle):
    edit(final_block(bundle), lambda b: b["rows"].append(b["rows"][0]))
    assert "recorded twice" in problems(bundle)


def test_wrong_answer(bundle):
    edit(final_block(bundle), lambda b: b["rows"][0].update(correct=False))
    assert "wrong answer" in problems(bundle)


def test_strategies_that_disagree(bundle):
    edit(final_block(bundle), lambda b: b["rows"][0].update(delta="0" * 64))
    assert "disagree" in problems(bundle)


# --- Tampering found by a review of the first checker. Each of these once passed. ----------------
def relabel(**values):
    return lambda b: [row.update(values) for row in b["rows"]]


def test_rows_moved_to_another_phase(bundle):
    edit(final_block(bundle), relabel(phase="ablation"))
    assert "phase differs from the planned block" in problems(bundle)


def test_rows_that_claim_another_graph(bundle):
    edit(final_block(bundle), relabel(size=100000, topology="dense"))
    assert "size differs from the planned block" in problems(bundle)


def test_relabeled_share(bundle):
    def change(block):
        for row in block["rows"]:
            if row["workload"] == "fraction-0.01":
                row["target"] = 1.0
    edit(final_block(bundle), change)
    assert "target does not match" in problems(bundle)


def test_realized_share_must_fit(bundle):
    edit(final_block(bundle), relabel(realized=0.0))
    assert "realized share does not follow" in problems(bundle)
    edit(final_block(bundle), relabel(realized=0.0, changed=0))
    assert "far from the planned share" in problems(bundle)


@pytest.mark.parametrize("phase", ["ablation", "validation", "train", "memory", "pilot"])
def test_emptied_blocks_in_any_phase(bundle, phase):
    path = sorted((bundle / "blocks").glob(f"{phase}-*.json"))[0]
    edit(path, lambda b: b.update(rows=[]))
    assert "required trials missing" in problems(bundle)


def test_faster_total_than_its_phases(bundle):
    edit(final_block(bundle), relabel(total_ns=5))
    assert "phase times do not add up" in problems(bundle)


def test_policy_that_was_not_fitted(bundle):
    """The digests match, but the threshold never came out of the tuning data."""
    from impact.optimizer.policy import load_policy
    old = load_policy(bundle / "policy.json").digest()
    edit(bundle / "policy.json", lambda p: p.update(threshold=0.77))
    new = load_policy(bundle / "policy.json").digest()
    edit(bundle / "fit.json", lambda f: f.update(policy_sha256=new))
    for path in (bundle / "blocks").glob("*.json"):
        path.write_text(path.read_text().replace(old, new))
    assert "the policy does not follow from the tuning data" in problems(bundle)


@pytest.mark.parametrize("name", ["report.md", "trials.csv", "planners.svg", "extra.md"])
def test_report_files_must_be_reproducible(bundle, name):
    (bundle / "report" / name).write_text("E wins everything")
    assert f"raw results: {name}" in problems(bundle)


def test_block_from_another_machine(bundle):
    edit(final_block(bundle), lambda b: b["machine"].update(cpu_model="Laptop"))
    assert "ran on another machine" in problems(bundle)


def test_failed_attempts_are_reported(bundle):
    row = {"utc": "x", "block": "final-1", "attempt": 1, "problem": "timeout"}
    with (bundle / "attempts.jsonl").open("a") as stream:
        stream.write(json.dumps(row) + chr(10))
    assert "raw results: report.md" in problems(bundle)
    assert analyze(bundle)["incidents"]["failed_attempts"] == 1


def test_mislabeled_strategy(bundle):
    def change(block):
        next(r for r in block["rows"] if r["strategy"] == "A")["path"] = ["incremental"]
    edit(final_block(bundle), change)
    assert "did not execute its own algorithm" in problems(bundle)


def test_fallback_does_not_count_as_a_strategy(bundle):
    def change(block):
        next(r for r in block["rows"] if r["strategy"] == "F")["fallback"] = "missing model"
    edit(final_block(bundle), change)
    assert "correctness fallback" in problems(bundle)


# --- Tampering found by a second review. Each of these once passed, too. ------------------------------
def set_first(strategy, **values):
    return lambda b: next(r for r in b["rows"] if r["strategy"] == strategy).update(values)


def test_wrong_answers_are_excused_only_for_weakened_rules(bundle):
    path = sorted((bundle / "blocks").glob("ablation-*.json"))[0]

    def change(block):
        row = next(r for r in block["rows"] if r["variant"] == "B no cached reuse")
        row.update(correct=False, wrong_records=3)
    edit(path, change)
    assert "wrong answer" in problems(bundle)


@pytest.mark.parametrize("strategy,values,text", [
    ("B", {"correct": 1}, "wrong answer"),
    ("B", {"realized": float("nan")}, "not finite"),
    ("D", {"planner_ns": -5}, "planner time"),
    ("A", {"nodes": 0}, "impossible amount of work"),
    ("E", {"batches": 9999}, "wrong number of saved batches")])
def test_impossible_numbers(bundle, strategy, values, text):
    edit(final_block(bundle), set_first(strategy, **values))
    assert text in problems(bundle)


def test_choice_against_its_own_prediction(bundle):
    def change(block):
        row = next(r for r in block["rows"] if r["strategy"] == "F")
        seen = row["predictions"]
        seen["A_ns"], seen["B_ns"] = seen["B_ns"], seen["A_ns"]
    edit(final_block(bundle), change)
    assert "does not follow from the recorded prediction" in problems(bundle)


def test_missing_batches(bundle):
    edit(final_block(bundle), lambda b: next(
        r for r in b["rows"] if r["strategy"] == "E").pop("trace_batches"))
    assert "batch trace missing" in problems(bundle)


def test_missing_oracle_checks(bundle):
    edit(final_block(bundle), lambda b: b.update(oracle_checks=1))
    assert "wrong number of oracle checks" in problems(bundle)


def test_attempts_must_fit_the_blocks(bundle):
    path = bundle / "attempts.jsonl"
    lines = path.read_text().splitlines()
    path.write_text(chr(10).join(lines[1:]) + chr(10))
    assert "no successful attempt" in problems(bundle)
    path.write_text(chr(10).join([*lines, lines[0]]) + chr(10))
    assert "2 successful attempts" in problems(bundle)


def test_changed_file(bundle):
    path = final_block(bundle)
    path.write_text(path.read_text().replace('"total_ns": ', '"total_ns": 1', 1))
    assert "file changed" in problems(bundle, reseal=False)


def test_added_file(bundle):
    (bundle / "extra.txt").write_text("x")
    assert "not in the manifest" in problems(bundle, reseal=False)


def test_changed_report(bundle):
    edit(bundle / "report" / "summary.json", lambda s: s.update(mismatches=5))
    assert "raw results: summary.json" in problems(bundle)


def test_changed_policy(bundle):
    edit(bundle / "policy.json", lambda p: p.update(threshold=0.77))
    assert "policy changed after it was frozen" in problems(bundle)


def test_changed_plan(bundle):
    edit(bundle / "plan.json", lambda p: p["blocks"].pop())
    assert "not the required plan" in problems(bundle)


def test_other_code(bundle):
    edit(bundle / "environment.json", lambda e: e.update(code_sha256="0" * 64))
    assert "other code" in problems(bundle)


def test_stale_block(bundle):
    edit(final_block(bundle), lambda b: b.update(began=1.0))
    assert "stale" in problems(bundle)


def test_workstation_result_without_the_host_key(bundle):
    other = {**PROOF, "key": "cd" * 32}
    runner.seal(bundle, other)
    found = problems(bundle, reseal=False)
    assert "start signature does not match" not in found and "manifest signature" in found


def test_block_from_a_workstation_run_mixed_in(bundle, good):
    """A substituted block fails, because only the host can sign the new list."""
    edit(final_block(bundle), lambda b: b["rows"][0].update(total_ns=1000))
    runner.seal(bundle, {**PROOF, "key": "cd" * 32})
    assert "manifest signature does not match" in problems(bundle, reseal=False)


def test_wrong_processor_and_no_proof(bundle):
    edit(bundle / "environment.json", lambda e: e.update(cpu_model="Laptop"))
    assert "wrong host" in problems(bundle)
    assert "cannot be confirmed" in " ".join(verify(bundle, "smoke", None, need_host=True))


def test_smoke_never_passes_as_the_full_study(bundle):
    assert "not the required plan" in " | ".join(verify(bundle, "t40-full", PROOF, True))


# --- Plan --------------------------------------------------------------------------------------------------
def test_plan_is_stable_and_complete():
    plan = make_plan("t40-full")
    assert plan == make_plan("t40-full")
    assert split_overlap(plan) == []
    assert plan["settings"]["sizes"] == [1000, 10000, 100000]
    final = [b for b in plan["blocks"] if b["phase"] == "final"]
    assert all(b["strategies"] == list("ABCDEF") for b in final)
    assert {b["topology"] for b in final} >= {"dense", "cyclic"}


def test_split_overlap_is_noticed():
    plan = make_plan("smoke")
    final = next(b for b in plan["blocks"] if b["phase"] == "final")
    plan["blocks"].append({**final, "phase": "train", "split": "train"})
    found = " ".join(split_overlap(plan))
    assert "template" in found and "seed" in found


# --- Interruption --------------------------------------------------------------------------------------------
def test_resume_cleans_up_and_keeps_finished_blocks(bundle):
    lost, kept = sorted((bundle / "blocks").glob("final-*.json"))[:2]
    kept_bytes = kept.read_bytes()
    lost.unlink()
    log = (bundle / "attempts.jsonl").read_text().splitlines(keepends=True)
    (bundle / "attempts.jsonl").write_text("".join(row for row in log if lost.stem not in row))
    (bundle / "finished.json").unlink()
    (bundle / "blocks" / "work-crashed").mkdir()
    (bundle / "blocks" / "x.partial").write_text("{")
    shutil.rmtree(bundle / "report")
    with pytest.raises(SystemExit):
        runner.execute("smoke", bundle, PROOF, False)
    environment = (bundle / "environment.json").read_text()
    edit(bundle / "environment.json", lambda e: e.update(cpu_model="Laptop", python="3.0"))
    with pytest.raises(SystemExit, match="cpu_model, python changed"):
        runner.execute("smoke", bundle, PROOF, True)
    (bundle / "environment.json").write_text(environment)
    runner.execute("smoke", bundle, PROOF, True)
    analyze(bundle)
    assert kept.read_bytes() == kept_bytes and lost.exists()
    assert not list((bundle / "blocks").glob("work-*"))
    assert problems(bundle) == ""
    # Deleting a finished block to measure it again is not an interruption.
    with (bundle / "attempts.jsonl").open("a") as stream:
        stream.write(next(row for row in log if lost.stem in row))
    assert f"{lost.stem}: 2 successful attempts" in problems(bundle)


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX signals; runs on the benchmark host")
def test_stopping_the_runner_leaves_no_child(tmp_path):
    run = tmp_path / "run"
    words = [sys.executable, str(ROOT / "benchmarks" / "runner.py"), "--run-dir", str(run)]
    job = subprocess.Popen(words, stdout=subprocess.DEVNULL, start_new_session=True)
    deadline = time.time() + 120
    while time.time() < deadline and len(list(run.glob("blocks/*.json"))) < 2:
        time.sleep(0.1)
    job.send_signal(signal.SIGTERM)
    assert job.wait(60) == 130
    time.sleep(0.5)
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            assert str(run).encode() not in entry.read_bytes()
        except OSError:
            continue
    done = len(list(run.glob("blocks/*.json")))
    assert subprocess.run([*words, "--resume"], stdout=subprocess.DEVNULL).returncode == 0
    assert done < len(list(run.glob("blocks/*.json"))) == len(make_plan("smoke")["blocks"])
