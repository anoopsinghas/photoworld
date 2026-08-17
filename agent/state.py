"""Local SQLite index of files the agent has seen.

Stored at ~/Library/Application Support/PhotoWorld/state.db on macOS. Tracks
each file by absolute path with its inode/size/mtime/sha and upload status so
that on restart we can reconcile without re-hashing every byte.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_DIR = Path.home() / "Library" / "Application Support" / "PhotoWorld"
DB_PATH = DB_DIR / "state.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path         TEXT PRIMARY KEY,
    inode        INTEGER NOT NULL,
    size         INTEGER NOT NULL,
    mtime        REAL NOT NULL,
    sha256       TEXT,
    status       TEXT NOT NULL,   -- new | hashing | uploading | done | skipped | failed
    server_id    INTEGER,
    last_error   TEXT,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_files_status ON files(status);
CREATE INDEX IF NOT EXISTS idx_files_sha    ON files(sha256);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    p = path or DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode = WAL")
    c.execute("PRAGMA foreign_keys = ON")
    return c


def init(path: Path | None = None) -> None:
    with connect(path) as c:
        c.executescript(SCHEMA)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def upsert(conn: sqlite3.Connection, path: str, inode: int, size: int, mtime: float, status: str) -> None:
    conn.execute(
        """
        INSERT INTO files (path, inode, size, mtime, status, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(path) DO UPDATE SET
            inode = excluded.inode,
            size  = excluded.size,
            mtime = excluded.mtime,
            status = excluded.status,
            updated_at = excluded.updated_at
        """,
        (path, inode, size, mtime, status, _now_iso()),
    )


def set_status(conn: sqlite3.Connection, path: str, status: str,
               sha256: str | None = None, server_id: int | None = None,
               last_error: str | None = None) -> None:
    conn.execute(
        """
        UPDATE files SET
            status = ?,
            sha256 = COALESCE(?, sha256),
            server_id = COALESCE(?, server_id),
            last_error = ?,
            updated_at = ?
        WHERE path = ?
        """,
        (status, sha256, server_id, last_error, _now_iso(), path),
    )


def get(conn: sqlite3.Connection, path: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM files WHERE path = ?", (path,)).fetchone()


def counts_by_status(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT status, COUNT(*) AS n FROM files GROUP BY status").fetchall()
    return {r["status"]: r["n"] for r in rows}
