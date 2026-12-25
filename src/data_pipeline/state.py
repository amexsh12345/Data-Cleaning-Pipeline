"""SQLite is the commit log. Output delivery is a separately atomic snapshot."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3


@contextmanager
def exclusive_run(output: Path):
    """OS-owned advisory lock is released even if the process is killed."""
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".run.lock").open("a+b") as handle:
        handle.seek(0)
        handle.write(b"0")
        handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("another process owns this output directory") from error
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class State:
    def __init__(self, path: Path, contract: str, resume=True):
        if path.exists() and not resume:
            raise ValueError("output state already exists; select a new output directory")
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sources (
                source TEXT PRIMARY KEY, path TEXT UNIQUE NOT NULL, checksum TEXT NOT NULL,
                bytes INTEGER NOT NULL, complete INTEGER NOT NULL DEFAULT 0,
                position INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS decisions (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT UNIQUE NOT NULL,
                source TEXT NOT NULL, position INTEGER NOT NULL, status TEXT NOT NULL,
                reasons TEXT NOT NULL, flags TEXT NOT NULL, payload TEXT,
                metrics TEXT NOT NULL, raw_hash TEXT, raw_text_hash TEXT,
                content_hash TEXT, representative TEXT, similarity REAL);
            CREATE INDEX IF NOT EXISTS decision_status ON decisions(status);
            CREATE INDEX IF NOT EXISTS decision_source ON decisions(source, position);
            CREATE TABLE IF NOT EXISTS exact_keys (key TEXT PRIMARY KEY, uid TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS key_uid ON exact_keys(uid);
        """)
        prior = self.get("contract")
        if prior and prior != contract:
            self.close()
            raise ValueError("processing configuration changed; use a new output directory")
        self.set("contract", contract)
        self.db.commit()

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value)))

    def insert(self, result, uid, include_rejected=False):
        record = result.get("record") if result["status"] == "kept" or include_rejected else None
        self.db.execute(
            """INSERT INTO decisions
            (uid,source,position,status,reasons,flags,payload,metrics,raw_hash,
             raw_text_hash,content_hash,representative,similarity) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                uid,
                result["source"],
                result["position"],
                result["status"],
                json.dumps(result["reasons"]),
                json.dumps(result["flags"]),
                json.dumps(record, ensure_ascii=False) if record is not None else None,
                json.dumps(result.get("metrics", {})),
                result.get("raw_hash"),
                result.get("raw_text_hash"),
                result.get("content_hash"),
                result.get("representative"),
                result.get("similarity"),
            ),
        )

    def close(self):
        self.db.close()
