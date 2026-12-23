"""Check everything with one command.

  python scripts/verify_all.py                      local correctness, about two minutes
  python scripts/verify_all.py --profile t40-full   a new full study on the benchmark host

The full mode always measures again. To look at an existing bundle, use
benchmarks/verify_bundle.py instead. Local checks never count as benchmark evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks import runner  # noqa: E402
from benchmarks.analyze import analyze  # noqa: E402
from benchmarks.verify_bundle import verify  # noqa: E402


def step(name: str, problems: list[str]) -> bool:
    print(f"{'FINDINGS' if problems else 'CLEAN'}: {name}", flush=True)
    for problem in problems[:20]:
        print("  ", problem)
    return not problems


def check_package() -> list[str]:
    """In a transferred copy, every listed file must have its original bytes."""
    listing = json.loads((ROOT / "PACKAGE.json").read_text())["files"]
    problems = [f"changed or missing: {name}" for name, digest in listing.items()
                if not (ROOT / name).is_file()
                or hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest]
    known = set(listing) | {"PACKAGE.json"}
    code = [path.relative_to(ROOT).as_posix() for folder in ("src", "benchmarks", "tests",
                                                             "verification", "scripts")
            for path in (ROOT / folder).rglob("*.py")]
    return problems + [f"file not in the package: {name}" for name in code if name not in known]


def note_remotes() -> None:
    """A clone always has a remote, so this is a reminder and not a failure."""
    found = subprocess.run(["git", "remote"], cwd=ROOT, capture_output=True, text=True,
                           errors="replace").stdout.split()
    print(f"NOTE: Git remotes: {', '.join(found) or 'none'}", flush=True)


def run_tool(*words: str, cwd: Path = ROOT) -> list[str]:
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    result = subprocess.run([sys.executable, *words], cwd=cwd, env=environment,
                            capture_output=True, text=True, errors="replace")
    lines = (result.stdout + result.stderr).strip().splitlines()
    print("  ", lines[-1] if lines else "no output")
    return [] if result.returncode == 0 else [f"exit code {result.returncode}", *lines[-12:]]


def study(profile: str, run: Path, proof: dict | None, resume: bool) -> list[str]:
    """Measure, report, seal, then verify the fresh bundle."""
    runner.prepare_process()
    runner.execute(profile, run, proof, resume)
    analyze(run)
    runner.seal(run, proof)
    return verify(run, profile, proof, need_host=profile == "t40-full")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", choices=("local", "t40-full"), default="local")
    parser.add_argument("--run-dir", type=Path, help="where the full study writes its evidence")
    parser.add_argument("--host-proof", type=Path,
                        default=os.environ.get("IMPACT_HOST_PROOF"),
                        help="private file that proves which host this is")
    parser.add_argument("--resume", action="store_true", help="continue an interrupted study")
    options = parser.parse_args()
    good = True
    if (ROOT / "PACKAGE.json").exists():
        good &= step("package files match their checksums", check_package())
    elif (ROOT / ".git").exists():
        note_remotes()
        good &= step("privacy scan", run_tool("scripts/privacy_scan.py"))
    good &= step("test suite", run_tool("-m", "pytest", "-q", "-p", "no:cacheprovider"))
    if not good:
        return 1

    if options.profile == "local":
        with tempfile.TemporaryDirectory() as folder:
            good &= step("demo from a clean folder",
                         run_tool("-m", "impact.cli", "demo", "--state", folder, cwd=Path(folder)))
            good &= step("small study and its bundle (not benchmark evidence)",
                         study("smoke", Path(folder).resolve() / "smoke", None, False))
        return 0 if good else 1

    proof_path = Path(options.host_proof) if options.host_proof else None
    if proof_path is None or not proof_path.is_file():
        print("FINDINGS: --host-proof is required, so the host can be confirmed")
        return 1
    proof = json.loads(proof_path.read_text())
    if runner.first_line("/proc/cpuinfo", "model name") != proof["cpu_model"]:
        print("FINDINGS: this is not the approved benchmark host")
        return 1
    run = (options.run_dir or ROOT / "runs" / "t40-full").resolve()
    good &= step("full study on the benchmark host", study("t40-full", run, proof,
                                                           options.resume))
    print(f"evidence: {run}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
