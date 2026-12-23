"""Run the whole study: preflight, pilot, train, validate, freeze, final, ablations, memory.

Each block is one child process. Finished blocks are kept, so --resume continues after an
interruption. Everything is written below the run folder.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks import fit as fitting  # noqa: E402
from benchmarks.machine import file_sha, fingerprint, first_line, packages  # noqa: E402
from benchmarks.plan import make_plan, plan_digest, split_overlap  # noqa: E402
from impact.optimizer.policy import load_policy  # noqa: E402

ATTEMPTS = 2
THREAD_NAMES = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
WAIT_BLOCK_S, WAIT_RUN_S = 600, 5400    # longest wait for a calmer host
waited_total = 0
child: subprocess.Popen | None = None


# --- Fingerprints and small files -------------------------------------------------------------
def write_json(path: Path, value) -> None:
    temporary = path.with_suffix(".partial")
    temporary.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="ascii")
    os.replace(temporary, path)


def append(path: Path, row: dict) -> None:
    with path.open("a", encoding="ascii") as stream:
        stream.write(json.dumps(row) + "\n")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sign(proof: dict, text: str) -> str:
    return hmac.new(bytes.fromhex(proof["key"]), text.encode(), hashlib.sha256).hexdigest()


# --- Preflight -----------------------------------------------------------------------------------
def environment(plan: dict, profile: str, proof: dict | None) -> dict:
    """Facts about the machine and the exact code, read from the machine itself."""
    package = ROOT / "PACKAGE.json"
    info = {
        "run_id": str(uuid.uuid4()), "profile": profile, "started": now(),
        "started_epoch": time.time(), "plan_sha256": plan["sha256"], **fingerprint(),
        "package": json.loads(package.read_text()) if package.exists() else None,
        "repository": "cross-ontology-impact", "command": sys.argv,
        "platform": platform.platform(),
        "cores_available": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity")
        else os.cpu_count(),
        "cpu_limit": first_line("/sys/fs/cgroup/cpu.max"),
        "memory_limit": first_line("/sys/fs/cgroup/memory.max"),
        "governor": first_line("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
        "threads": {name: os.environ.get(name, "") for name in THREAD_NAMES},
        "packages": packages(),
        "disk_free_bytes": shutil.disk_usage(ROOT).free,
        "load_at_start": list(os.getloadavg()) if hasattr(os, "getloadavg") else None}
    if proof:
        info["host_proof"] = sign(proof, f"{info['run_id']}|{plan['sha256']}|"
                                         f"{info['code_sha256']}|{info['cpu_model']}")
    return info


# --- Staying out of the way ---------------------------------------------------------------------------
def headroom(log: Path) -> None:
    """Wait between blocks while the host is short of memory or busy, within fixed limits."""
    global waited_total
    waited = 0
    while Path("/proc/meminfo").exists():
        free_kb = int(first_line("/proc/meminfo", "MemAvailable").split()[0])
        load = os.getloadavg()[0]
        append(log, {"utc": now(), "mem_available_kb": free_kb, "load1": round(load, 2),
                     "disk_free": shutil.disk_usage(ROOT).free, "waited_s": waited})
        calm = free_kb > 5_000_000 and load < 8.0
        if calm or waited >= WAIT_BLOCK_S or waited_total >= WAIT_RUN_S:
            return
        time.sleep(30)
        waited += 30
        waited_total += 30


def stop_child(*_) -> None:
    """Leave no orphan when this job is told to stop. Other processes are never touched."""
    if child is not None and child.poll() is None:
        child.terminate()
        try:
            child.wait(20)
        except subprocess.TimeoutExpired:
            child.kill()
    sys.exit(130)


# --- Blocks ---------------------------------------------------------------------------------------------
def finished(path: Path, policy_sha: str | None) -> bool:
    if not path.exists():
        return False
    return policy_sha is None or json.loads(path.read_text())["policy"] == policy_sha


def worker_command(run: Path, block_id: str, output: Path, policy: Path | None) -> list[str]:
    command = [sys.executable, str(ROOT / "benchmarks" / "worker.py"), "--plan",
               str(run / "plan.json"), "--block", block_id, "--output", str(output)]
    return command + (["--policy", str(policy)] if policy else [])


def run_blocks(run: Path, plan: dict, phase: str, policy: Path | None) -> None:
    global child
    policy_sha = load_policy(policy).digest() if policy else None
    blocks = [block for block in plan["blocks"] if block["phase"] == phase]
    for number, block in enumerate(blocks, 1):
        output = run / "blocks" / f"{block['id']}.json"
        if finished(output, policy_sha):
            continue
        for attempt in range(1, ATTEMPTS + 1):
            headroom(run / "resources.jsonl")
            started = time.time()
            child = subprocess.Popen(worker_command(run, block["id"], output, policy), cwd=ROOT,
                                     stderr=subprocess.PIPE, text=True, errors="replace")
            try:
                _, errors = child.communicate(timeout=plan["settings"]["block_timeout_s"])
                problem = "" if child.returncode == 0 else f"exit code {child.returncode}"
            except subprocess.TimeoutExpired:
                child.kill()
                _, errors = child.communicate()
                problem = "timeout"
            append(run / "attempts.jsonl", {
                "utc": now(), "block": block["id"], "attempt": attempt, "pid": child.pid,
                "seconds": round(time.time() - started, 1), "problem": problem,
                "stderr": errors[-2000:]})
            print(f"{now()} {phase} {number}/{len(blocks)} {block['id']} "
                  f"{time.time() - started:.0f}s {problem or 'ok'}", flush=True)
            if not problem:
                break
            for leftover in (run / "blocks").glob("work-*"):
                shutil.rmtree(leftover, ignore_errors=True)
        else:
            raise SystemExit(f"block {block['id']} failed {ATTEMPTS} times")


def pilot_report(run: Path, plan: dict) -> dict:
    """The first block, at the largest size, shows whether a million records could fit."""
    block = next(b for b in plan["blocks"] if b["phase"] == "pilot")
    saved = json.loads((run / "blocks" / f"{block['id']}.json").read_text())
    limit = json.loads((run / "environment.json").read_text())["memory_limit"]
    projected_kb = saved["peak_memory_kb"] * 1_000_000 / block["size"]
    fits = limit.isdigit() and projected_kb * 1024 < 0.8 * int(limit)
    return {
        "block": block["id"], "seconds": round(saved["ended"] - saved["began"], 1),
        "peak_memory_kb": saved["peak_memory_kb"], "memory_limit": limit,
        "projected_million_peak_kb": round(projected_kb), "million_fits": fits,
        "decision": "Memory would allow a million records, but that optional tier is not in the "
                    "frozen plan." if fits else
                    "The optional million-record tier is excluded: projected peak memory is over "
                    "80 percent of the approved limit, or the limit is unknown."}


# --- The whole study ---------------------------------------------------------------------------------------
def execute(profile: str, run: Path, proof: dict | None, resume: bool) -> Path:
    if run.exists() and any(run.iterdir()) and not resume:
        raise SystemExit("the run folder is not empty; use --resume or a new folder")
    (run / "blocks").mkdir(parents=True, exist_ok=True)
    for leftover in (run / "blocks").glob("work-*"):
        shutil.rmtree(leftover, ignore_errors=True)
    plan = make_plan(profile)
    if split_overlap(plan):
        raise SystemExit(f"data splits overlap: {split_overlap(plan)}")
    if (run / "environment.json").exists():
        saved = json.loads((run / "plan.json").read_text())
        info = json.loads((run / "environment.json").read_text())
        moved = [name for name, value in fingerprint().items() if info[name] != value]
        if saved["sha256"] != plan_digest(plan):
            moved.append("plan")
        if moved:
            raise SystemExit(f"{', '.join(moved)} changed since this run started; start a new run")
        append(run / "attempts.jsonl", {"utc": now(), "block": "resume", "problem": ""})
    else:
        write_json(run / "plan.json", plan)
        write_json(run / "environment.json", environment(plan, profile, proof))

    run_blocks(run, plan, "pilot", None)
    write_json(run / "pilot.json", pilot_report(run, plan))
    run_blocks(run, plan, "train", None)
    prices = run / "training-prices.json"
    fitting.fit_first_prices(run / "blocks", prices)
    run_blocks(run, plan, "validation", prices)
    policy = run / "policy.json"
    if not (run / "fit.json").exists():       # frozen once, never fitted again on resume
        report = fitting.fit(run / "blocks", policy)
        report["frozen"] = now()
        report["frozen_epoch"] = time.time()
        write_json(run / "fit.json", report)
    for phase in ("final", "ablation", "memory"):
        run_blocks(run, plan, phase, policy)
    write_json(run / "finished.json", {"utc": now(), "epoch": time.time()})
    return run


def seal(run: Path, proof: dict | None) -> None:
    """List every file with its checksum, then sign the list."""
    lines = [f"{file_sha(path)}  {path.relative_to(run).as_posix()}"
             for path in sorted(run.rglob("*")) if path.is_file()
             and path.name not in ("MANIFEST.sha256", "MANIFEST.sig", "console.log")]
    text = "\n".join(lines) + "\n"
    (run / "MANIFEST.sha256").write_text(text, encoding="ascii", newline="\n")
    if proof:
        (run / "MANIFEST.sig").write_text(sign(proof, text) + "\n", encoding="ascii",
                                          newline="\n")


def prepare_process() -> None:
    signal.signal(signal.SIGTERM, stop_child)
    signal.signal(signal.SIGINT, stop_child)
    for name in THREAD_NAMES:
        os.environ[name] = "1"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("smoke", "t40-full"), default="smoke")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--host-proof", type=Path)
    parser.add_argument("--resume", action="store_true")
    options = parser.parse_args()
    proof = json.loads(options.host_proof.read_text()) if options.host_proof else None
    prepare_process()
    execute(options.profile, options.run_dir.resolve(), proof, options.resume)
    return 0


if __name__ == "__main__":
    sys.exit(main())
