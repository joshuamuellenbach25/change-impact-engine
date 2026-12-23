"""Refuse tracked files that hold secrets, private paths, addresses or private names.

Run it before every commit:  python scripts/privacy_scan.py [--terms FILE]
Private names live in a file outside this repository. Without it, only the general
patterns are checked and the report says so.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLASH = "[" + chr(92) * 2 + "/]"  # either kind of slash
PATTERNS = {
    "private key": re.compile("BEGIN [A-Z ]*PRIVATE" + " KEY"),
    "token": re.compile("(ghp_|sk-|xox[bp]-|AKIA)[A-Za-z0-9_-]{12,}"),
    "e-mail address": re.compile("[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+[.][A-Za-z]{2,}"),
    "home folder": re.compile("(Users|home|mnt)" + SLASH + "[A-Za-z0-9_.-]+"),
    "private address": re.compile("(?<![0-9.])(10|100|192[.]168|172[.](1[6-9]|2[0-9]|3[01]))"
                                  "([.][0-9]{1,3}){2,3}(?![0-9.])"),
}
ALLOWED = ("@example.invalid",)


def tracked_files() -> list[Path]:
    """Tracked files plus new files that Git would add."""
    listing = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT,
                             capture_output=True, check=True).stdout.decode()
    return [ROOT / name for name in listing.split(chr(0)) if name and (ROOT / name).is_file()]


def scan(paths: list[Path], terms: list[str]) -> list[str]:
    findings = []
    for path in paths:
        data = path.read_bytes()
        name = path.name
        if path.suffix in (".png", ".gz", ".whl"):
            text = data.decode("latin-1")
            checks = {}
        else:
            text = data.decode("utf-8", errors="replace")
            checks = PATTERNS
            if any(ord(letter) > 126 for letter in text):
                findings.append(f"{name}: characters outside plain ASCII")
        for number, line in enumerate(text.splitlines(), 1):
            for label, pattern in checks.items():
                hit = pattern.search(line)
                if hit and not any(item in line for item in ALLOWED):
                    findings.append(f"{name}:{number}: {label}")
            lowered = line.lower()
            findings += [f"{name}:{number}: private term number {position}"
                         for position, term in enumerate(terms, 1) if term in lowered]
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--terms", type=Path, help="private word list, one per line")
    options = parser.parse_args()
    terms = []
    if options.terms:
        terms = [line.strip().lower() for line in options.terms.read_text().splitlines()
                 if line.strip()]
    paths = tracked_files()
    findings = scan(paths, terms)
    for finding in findings:
        print("FINDING", finding)
    state = "FINDINGS" if findings else "CLEAN"
    print(f"{state}: {len(paths)} files, {len(terms)} private terms, {len(findings)} findings")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
