"""Facts that tie a measurement to one machine, one Python setup and one version of the code."""

from __future__ import annotations

import hashlib
import json
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Everything that can change a measured number. Reports, screens and docs are left out, so
# they may improve without making finished measurements look like other code.
MEASURED_CODE = ("src/impact/*.py", "src/impact/algorithms/*.py", "src/impact/optimizer/*.py",
                 "benchmarks/worker.py", "benchmarks/runner.py", "benchmarks/plan.py",
                 "benchmarks/generator.py", "benchmarks/fit.py", "benchmarks/machine.py",
                 "verification/oracle.py")
SCREEN_CODE = ("cli.py", "demo.py", "identity.py", "mcp_server.py", "exports.py", "service.py",
               "explain.py", "history.py")        # no benchmark block runs any of these


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_sha() -> str:
    """One fingerprint for the measured code, independent of line endings."""
    total = hashlib.sha256()
    for pattern in MEASURED_CODE:
        for path in sorted(ROOT.glob(pattern)):
            if path.name not in SCREEN_CODE:
                total.update(path.relative_to(ROOT).as_posix().encode())
                total.update(path.read_bytes().replace(bytes([13, 10]), bytes([10])))
    return total.hexdigest()


def first_line(path: str, wanted: str = "") -> str:
    """The first line of a small system file, or the value after a wanted name."""
    try:
        for line in Path(path).read_text().splitlines():
            if line.startswith(wanted):
                return line.split(":", 1)[-1].strip() if wanted else line.strip()
    except OSError:
        pass
    return "unknown"


def packages() -> dict[str, str]:
    return {item.metadata["Name"]: item.version for item in metadata.distributions()}


def fingerprint() -> dict[str, str]:
    """Must be the same for the start record and for every block of a run."""
    listing = json.dumps(sorted(packages().items()))
    return {"cpu_model": first_line("/proc/cpuinfo", "model name"), "python": sys.version,
            "packages_sha256": hashlib.sha256(listing.encode()).hexdigest(),
            "code_sha256": code_sha()}
