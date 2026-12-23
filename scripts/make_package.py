"""Build the benchmark package from committed files only, with a checksum for each file.

  python scripts/make_package.py --wheels FOLDER --output FILE.tar.gz
The package never holds Git data, untracked files, settings or raw results.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = ("src/", "benchmarks/", "verification/", "tests/", "scripts/", "docs/", "examples/")
ALLOWED_FILES = ("pyproject.toml", "requirements.lock", "README.md")


def git(*words: str) -> bytes:
    return subprocess.run(["git", *words], cwd=ROOT, check=True, capture_output=True).stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if git("status", "--porcelain").strip():
        raise SystemExit("commit your work first; the package is built from the last commit")
    commit = git("rev-parse", "HEAD").decode().strip()
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", "HEAD"))) as archive:
        for item in archive:
            if item.isfile() and (item.name.startswith(ALLOWED) or item.name in ALLOWED_FILES):
                files[item.name] = archive.extractfile(item).read()
    for wheel in sorted(options.wheels.glob("*.whl")):
        files[f"wheels/{wheel.name}"] = wheel.read_bytes()
    listing = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    files["PACKAGE.json"] = json.dumps({"commit": commit, "files": listing}, indent=1).encode()
    with tarfile.open(options.output, "w:gz") as archive:
        for name, data in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o644
            archive.addfile(entry, io.BytesIO(data))
    digest = hashlib.sha256(options.output.read_bytes()).hexdigest()
    print(json.dumps({"commit": commit, "files": len(files), "sha256": digest,
                      "bytes": options.output.stat().st_size}))


if __name__ == "__main__":
    main()
