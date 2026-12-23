"""Write requirements.lock with the hash of every wheel in the given folders."""

import hashlib
import sys
from collections import defaultdict
from pathlib import Path

found = defaultdict(set)
for folder in sys.argv[1:]:
    for wheel in Path(folder).glob("*.whl"):
        name, version = wheel.name.split("-")[:2]
        key = f"{name.lower().replace('_', '-')}=={version}"
        found[key].add(hashlib.sha256(wheel.read_bytes()).hexdigest())
joiner = " " + chr(92) + chr(10) + "    "
lines = ["# Training, tests and benchmarks only. The engine itself needs no packages."]
for key in sorted(found):
    marker = ' ; sys_platform == "win32"' if key.startswith("colorama") else ""
    lines.append(joiner.join([key + marker, *(f"--hash=sha256:{h}" for h in sorted(found[key]))]))
Path("requirements.lock").write_text(chr(10).join(lines) + chr(10), encoding="ascii", newline=chr(10))
