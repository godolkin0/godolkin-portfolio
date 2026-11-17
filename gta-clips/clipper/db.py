"""State and the decision log. SQLite, one file, no server.

The log is the product: every decision is written down, skips and holds
especially. A pipeline that records only what it did hides what it decided not
to do, and that is where the bugs live.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS recordings (
  id TEXT PRIMARY KEY,               -- sha256 prefix of the file bytes
  path TEXT NOT NULL,
  original_name TEXT NOT NULL,
  source_id TEXT NOT NULL,
  story_folder INTEGER NOT NULL DEFAULT 0,
  size INTEGER, duration REAL, width INTEGER, height INTEGER, fps REAL,
  has_audio INTEGER, recorded_at TEXT,
  status TEXT NOT NULL,              -- new | done | skipped | error
  reason TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clips (
  id TEXT PRIMARY KEY,
  recording_id TEXT NOT NULL REFERENCES recordings(id),
  start REAL NOT NULL, end REAL NOT NULL, peak REAL NOT NULL,
  score REAL NOT NULL, category TEXT, layout TEXT,
  status TEXT NOT NULL,              -- held | ready | posted | published | failed | rejected | skipped | test
  reasons TEXT NOT NULL DEFAULT '[]',
  caption TEXT, hook TEXT, caption_source TEXT, caption_confidence REAL,
  transcript TEXT, music_score REAL, cinematic_fraction REAL,
  fingerprint TEXT, video_path TEXT, poster_path TEXT, thumb_offset_ms INTEGER,
  media_key TEXT, media_url TEXT, media_size INTEGER, media_verified_at TEXT,
  facts TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  clip_id TEXT NOT NULL REFERENCES clips(id),
  channel_id TEXT NOT NULL,
  service TEXT NOT NULL,
  state TEXT NOT NULL,               -- creating | unknown | retry | waiting | draft | scheduled | sending | sent | error | failed | deleted
  buffer_post_id TEXT, text TEXT NOT NULL, media_url TEXT,
  scheduling_type TEXT, due_at TEXT, sent_at TEXT, external_link TEXT,
  attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at TEXT, last_error TEXT,
  last_checked_at TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE (clip_id, channel_id)       -- the hard stop against double posting
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, level TEXT NOT NULL,
  step TEXT NOT NULL,                -- signal_in | normalise | classify | decide | act | notify | log
  kind TEXT NOT NULL, ref TEXT, message TEXT NOT NULL, data TEXT
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class DB:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.lock = threading.RLock()

    # -- generic helpers -------------------------------------------------
    def q(self, sql: str, args=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def one(self, sql: str, args=()) -> sqlite3.Row | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args=()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid

    def update(self, table: str, key: str, key_value, **fields) -> None:
        fields["updated_at"] = now_iso()
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.x(f"UPDATE {table} SET {cols} WHERE {key} = ?", (*fields.values(), key_value))

    # -- kv --------------------------------------------------------------
    def get(self, key: str, default=None):
        row = self.one("SELECT value FROM kv WHERE key = ?", (key,))
        return json.loads(row["value"]) if row else default

    def set(self, key: str, value) -> None:
        self.x("INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
               (key, json.dumps(value)))

    # -- the log ---------------------------------------------------------
    def log(self, step: str, kind: str, message: str, ref: str | None = None,
            level: str = "info", **data) -> None:
        self.x("INSERT INTO events(ts, level, step, kind, ref, message, data) VALUES(?,?,?,?,?,?,?)",
               (now_iso(), level, step, kind, ref, message, json.dumps(data, default=str) if data else None))
        tag = {"info": " ", "warn": "!", "error": "X"}.get(level, " ")
        print(f"[{tag}] {step:<9} {kind:<22} {ref or '':<16} {message}", flush=True)

    @property
    def paused(self) -> bool:
        return bool(self.get("paused", False))
