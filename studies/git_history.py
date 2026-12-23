"""Turn the real history of a public Dart repository into impact transactions. Read-only.

Record: one .dart file. Revision: one version of its content. Link: one import, export or part
line that points at another file of the repository. A file's links are renewed whenever the file
itself changes, with the current versions of their targets as the basis. So a file counts as
outdated when the public surface of something it uses changed after its own last edit.

The public surface is a text rule, not a compiler: lines with at most two leading spaces that do
not start with a comment, an underscore, a closing bracket or an import.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
import subprocess
from collections import Counter
from pathlib import Path

NEEDS = re.compile(rb"^\s*(?:import|export|part)\s+['\"]([^'\"]+)['\"]", re.M)
PUBLIC = re.compile(rb"^ {0,2}(?![\s/_}\])]|import\b|part\b).+$", re.M)
ENV = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0"}


class Repo:
    """Reads one local clone with git's own reading commands."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.reader = subprocess.Popen(
            ["git", "-C", str(folder), "cat-file", "--batch"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, env=ENV)

    def git(self, *words: str) -> str:
        return subprocess.run(["git", "-C", str(self.folder), *words], env=ENV, check=True,
                              capture_output=True).stdout.decode("utf-8", "replace")

    def blob(self, name: str) -> bytes:
        self.reader.stdin.write(name.encode() + b"\n")
        self.reader.stdin.flush()
        size = int(self.reader.stdout.readline().split()[2])
        return self.reader.stdout.read(size + 1)[:-1]

    def close(self) -> None:
        self.reader.stdin.close()
        self.reader.wait()


def short(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


class History:
    """Builds the start state and one transaction for each commit."""

    ending, surface = ".dart", PUBLIC

    def __init__(self, repo: Repo, commits: int, skip: int = 0) -> None:
        self.repo = repo
        names = repo.git("log", "--first-parent", "--format=%H", "-n", str(commits + 1),
                         f"--skip={skip}", "HEAD", "--", f"*{self.ending}").split()
        self.start, self.commits = names[-1], names[-2::-1]
        self.version: dict[str, int] = {}          # file -> number of its newest revision
        self.alive: set[str] = set()
        self.links = 0
        self.skipped = Counter()                   # imports that are not followed, by cause
        self.packages: dict[str, str] = {}
        self.day = "2000-01-01"

    def _date(self, commit: str) -> str:
        self.day = max(self.day, self.repo.git("log", "-1", "--format=%cs", commit).strip())
        return self.day

    def first(self) -> dict:
        files = []
        for line in self.repo.git("ls-tree", "-r", self.start).splitlines():
            meta, path = line.split("\t", 1)
            if path.endswith("pubspec.yaml"):
                found = re.search(rb"^name:\s*(\S+)", self.repo.blob(meta.split()[2]), re.M)
                if found:
                    self.packages.setdefault(found[1].decode(), posixpath.dirname(path))
            elif path.endswith(self.ending):
                files.append((path, meta.split()[2]))
        return {"known": self._date(self.start), "events": self._events(files, [])}

    def step(self, commit: str) -> dict:
        written, removed = [], []
        for line in self.repo.git("diff-tree", "-r", "--no-renames", f"{commit}^1", commit, "--",
                                  f"*{self.ending}").splitlines():
            meta, path = line.split("\t", 1)
            parts = meta.split()
            if parts[4] == "D":
                removed.append(path)
            else:
                written.append((path, parts[3]))
        return {"known": self._date(commit), "events": self._events(written, removed)}

    def _events(self, written: list, removed: list) -> list[dict]:
        events, links = [], []
        for path in removed:
            self.alive.discard(path)
            self._learn(path, b"")
            events.append({"kind": "set_revision_state", "record": path, "state": "WITHDRAWN",
                           "revision": f"r{self.version[path]}"})
        bodies = {path: self.repo.blob(blob) for path, blob in written}
        for path, body in bodies.items():
            if path not in self.version:
                events.append({"kind": "add_record", "record": path, "source": "git",
                               "type": "file", "independent_evidence": True})
            elif path in self.alive:
                events.append({"kind": "set_revision_state", "record": path, "state": "RETIRED",
                               "revision": f"r{self.version[path]}"})
            self.version[path] = self.version.get(path, -1) + 1
            self.alive.add(path)
            self._learn(path, body)
            surface = b"\n".join(line.rstrip() for line in self.surface.findall(body))
            events.append({"kind": "add_revision", "record": path, "state": "APPROVED",
                           "revision": f"r{self.version[path]}",
                           "properties": {"surface": short(surface), "content": short(body)}})
        for path, body in bodies.items():
            for target in sorted(self._targets(path, body)):
                self.links += 1
                links.append({"kind": "add_link", "link": f"L{self.links}", "dependent": path,
                              "target_ref": target, "policy": "FOLLOW", "strength": "STRICT",
                              "fields": ["surface"], "basis_revision": f"r{self.version[target]}",
                              "dependent_revision": f"r{self.version[path]}"})
        return events + links

    def _learn(self, path: str, body: bytes) -> None:
        """Dart names its files in the import lines, so nothing has to be remembered."""

    def _targets(self, path: str, body: bytes) -> set[str]:
        found = set()
        for raw in NEEDS.findall(body):
            uri = raw.decode("utf-8", "replace")
            if uri.startswith("package:"):
                name, _, rest = uri[8:].partition("/")
                if name not in self.packages:
                    self.skipped["outside package"] += 1
                    continue
                target = posixpath.normpath(posixpath.join(self.packages[name], "lib", rest))
            elif ":" in uri:
                self.skipped["sdk"] += 1
                continue
            else:
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), uri))
            if target not in self.alive:
                self.skipped["no such file"] += 1
            elif target != path:
                found.add(target)
        return found


class SwiftHistory(History):
    """Swift files see each other without imports. A link means: uses a type declared there."""

    ending = ".swift"
    surface = re.compile(rb"^ {0,4}(?![\s/}\])]|import\b|private\b|fileprivate\b).+$", re.M)
    declared = re.compile(rb"\b(?:class|struct|enum|protocol|actor|typealias)\s+([A-Z]\w*)")
    word = re.compile(rb"\b[A-Z]\w*")

    def __init__(self, repo: Repo, commits: int, skip: int = 0) -> None:
        self.types: dict[str, set[bytes]] = {}     # file -> types it declares
        self.homes: dict[bytes, set[str]] = {}     # type -> files that declare it
        super().__init__(repo, commits, skip)

    def _learn(self, path: str, body: bytes) -> None:
        for name in self.types.get(path, ()):
            self.homes[name].discard(path)
        self.types[path] = set(self.declared.findall(body))
        for name in self.types[path]:
            self.homes.setdefault(name, set()).add(path)

    def _targets(self, path: str, body: bytes) -> set[str]:
        used = set(self.word.findall(body)) - self.types[path]
        return {home for name in used for home in self.homes.get(name, ())} - {path}
