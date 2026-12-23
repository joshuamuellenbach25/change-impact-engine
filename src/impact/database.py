"""SQLite storage: append-only events plus the saved decisions."""

from __future__ import annotations

import json
import sqlite3
from operator import itemgetter
from pathlib import Path
from typing import Iterable, Iterator

from .models import Decision, Reason

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transactions (id INTEGER PRIMARY KEY, known TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, transaction_id INTEGER NOT NULL, effective TEXT NOT NULL,
    kind TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS identity_decisions (
    seq INTEGER PRIMARY KEY, ref TEXT NOT NULL, record TEXT, state TEXT NOT NULL,
    note TEXT NOT NULL, effective TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (
    record TEXT PRIMARY KEY, status INTEGER NOT NULL, revision TEXT, body TEXT NOT NULL)
    WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
WHEN (SELECT value FROM meta WHERE key = 'scratch') IS NOT 'yes'
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS identity_no_update BEFORE UPDATE ON identity_decisions
BEGIN SELECT RAISE(ABORT, 'identity decisions are append-only'); END;
CREATE TRIGGER IF NOT EXISTS identity_no_delete BEFORE DELETE ON identity_decisions
WHEN (SELECT value FROM meta WHERE key = 'scratch') IS NOT 'yes'
BEGIN SELECT RAISE(ABORT, 'identity decisions are append-only'); END;
"""


def _pack(decision: Decision) -> str:
    return json.dumps([decision.affected, decision.reasons], separators=(",", ":"))


def _unpack(status: int, revision: str | None, body: str) -> Decision:
    affected, reasons = json.loads(body)
    return Decision(status, revision, tuple((name, level) for name, level in affected),
                    tuple(Reason(*item) for item in reasons))


class Store:
    """One private database file. `scratch` marks a benchmark copy that may be rewound."""

    def __init__(self, path: Path | str, scratch: bool = False) -> None:
        self.path = path
        self.connection = sqlite3.connect(str(path), isolation_level=None)
        self.connection.execute("PRAGMA journal_mode=WAL")
        # Survives a program crash. A power cut may lose the newest commits, never corrupt.
        self.connection.execute("PRAGMA synchronous=NORMAL")
        self.connection.execute("PRAGMA cache_size=-65536")    # 64 MB, given in kilobytes
        self.connection.executescript(SCHEMA)
        if scratch:
            self.set_meta("scratch", "yes")
            self.connection.execute("PRAGMA wal_autocheckpoint=0")    # see settle()

    def close(self) -> None:
        self.connection.close()

    # --- Small settings ---------------------------------------------------------------
    def set_meta(self, key: str, value: str) -> None:
        self.connection.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    def get_meta(self, key: str) -> str | None:
        row = self.connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    # --- Events ------------------------------------------------------------------------
    def transactions(self) -> Iterator[dict]:
        rows = self.connection.execute(
            "SELECT t.id, t.known, e.body FROM transactions t "
            "LEFT JOIN events e ON e.transaction_id = t.id ORDER BY t.id, e.seq")
        current, result = None, None
        for number, known, body in rows:
            if number != current:
                if result is not None:
                    yield result
                current, result = number, {"known": known, "events": []}
            if body is not None:
                result["events"].append(json.loads(body))
        if result is not None:
            yield result

    def _add_events(self, transaction: dict, first_seq: int) -> None:
        run = self.connection
        number = run.execute("INSERT INTO transactions (known) VALUES (?)",
                             (transaction["known"],)).lastrowid
        rows, mappings = [], []
        for seq, event in enumerate(transaction["events"], first_seq):
            effective = event.get("effective") or transaction["known"]
            rows.append((seq, number, effective, event["kind"],
                         json.dumps(event, separators=(",", ":"))))
            if event["kind"] == "set_mapping":
                mappings.append((seq, event["ref"], event.get("record"), event["state"],
                                 event.get("note", ""), effective))
        run.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?)", rows)
        if mappings:
            run.executemany("INSERT INTO identity_decisions VALUES (?, ?, ?, ?, ?, ?)", mappings)

    # --- Atomic commits --------------------------------------------------------------------
    def commit(self, transactions: Iterable[tuple[dict, int]],
               delta: dict[str, Decision | None], decided_seq: int) -> None:
        """Save events and changed decisions together, or nothing at all."""
        run = self.connection
        run.execute("BEGIN IMMEDIATE")
        try:
            for transaction, first_seq in transactions:
                self._add_events(transaction, first_seq)
            self._write_decisions(delta)
            run.execute("INSERT OR REPLACE INTO meta VALUES ('decided_seq', ?)",
                        (str(decided_seq),))
            run.execute("COMMIT")
        except BaseException:
            if run.in_transaction:
                run.execute("ROLLBACK")
            raise

    def _write_decisions(self, delta: dict[str, Decision | None]) -> None:
        # Key order touches each page of the table once, so large commits write far less.
        saved = ((name, item.status, item.revision, _pack(item))
                 for name, item in sorted(delta.items(), key=itemgetter(0)) if item is not None)
        self.connection.executemany("INSERT OR REPLACE INTO decisions VALUES (?, ?, ?, ?)", saved)
        self.connection.executemany("DELETE FROM decisions WHERE record = ?",
                                    ((name,) for name, item in delta.items() if item is None))

    def rewind(self, seq: int, old: dict[str, Decision | None]) -> None:
        """Benchmark only: remove the newest transaction and restore old decisions."""
        run = self.connection
        run.execute("BEGIN IMMEDIATE")
        run.execute("DELETE FROM events WHERE seq > ?", (seq,))
        run.execute("DELETE FROM identity_decisions WHERE seq > ?", (seq,))
        run.execute("DELETE FROM transactions WHERE id = (SELECT MAX(id) FROM transactions)")
        self._write_decisions(old)
        run.execute("INSERT OR REPLACE INTO meta VALUES ('decided_seq', ?)", (str(seq),))
        run.execute("COMMIT")

    def settle(self) -> None:
        """Benchmark only: move the log into the table now, between two trials.

        SQLite normally does this by itself after 4 MB of log, inside whichever commit happens
        to come next. On a slow disk that made equal commits differ up to nine times. A scratch
        copy can be rebuilt, so this step also skips waiting for the disk.
        """
        log = Path(f"{self.path}-wal")
        if log.exists() and log.stat().st_size > 500_000:
            self.connection.execute("PRAGMA synchronous=OFF")
            self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            self.set_meta("settled", "yes")        # the first write of a new log also syncs
            self.connection.execute("PRAGMA synchronous=NORMAL")

    # --- Saved decisions ---------------------------------------------------------------------
    def decisions(self) -> dict[str, Decision]:
        rows = self.connection.execute("SELECT record, status, revision, body FROM decisions")
        return {name: _unpack(status, revision, body) for name, status, revision, body in rows}
