import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterable

DB_PATH = os.environ.get("PHOTOWORLD_DB", "./photoworld.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
    id                INTEGER PRIMARY KEY,
    sha256            TEXT NOT NULL UNIQUE,
    size_bytes        INTEGER NOT NULL,
    original_filename TEXT NOT NULL,
    rel_path          TEXT NOT NULL,
    content_type      TEXT NOT NULL,
    object_name       TEXT NOT NULL,
    uploaded_at       TEXT NOT NULL,
    par_url           TEXT,
    par_expires_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_photos_size_filename ON photos(size_bytes, original_filename);
CREATE INDEX IF NOT EXISTS idx_photos_uploaded_at   ON photos(uploaded_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS pending_uploads (
    upload_id         TEXT PRIMARY KEY,
    sha256            TEXT NOT NULL UNIQUE,
    size_bytes        INTEGER NOT NULL,
    original_filename TEXT NOT NULL,
    rel_path          TEXT NOT NULL,
    content_type      TEXT NOT NULL,
    object_name       TEXT NOT NULL,
    registered_at     TEXT NOT NULL,
    par_expires_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pending_registered_at ON pending_uploads(registered_at);
"""


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with connect() as c:
        c.executescript(SCHEMA)


def _row_to_photo(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "sha256": row["sha256"],
        "size_bytes": row["size_bytes"],
        "original_filename": row["original_filename"],
        "rel_path": row["rel_path"],
        "content_type": row["content_type"],
        "object_name": row["object_name"],
        "uploaded_at": row["uploaded_at"],
        "par_url": row["par_url"],
        "par_expires_at": row["par_expires_at"],
    }


def insert_photo(
    *,
    sha256: str,
    size_bytes: int,
    original_filename: str,
    rel_path: str,
    content_type: str,
    object_name: str,
) -> dict:
    uploaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as c:
        cur = c.execute(
            """
            INSERT INTO photos (sha256, size_bytes, original_filename, rel_path,
                                content_type, object_name, uploaded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (sha256, size_bytes, original_filename, rel_path,
             content_type, object_name, uploaded_at),
        )
        row = c.execute("SELECT * FROM photos WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _row_to_photo(row)


def find_by_sha(sha256: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM photos WHERE sha256 = ?", (sha256,)).fetchone()
        return _row_to_photo(row) if row else None


def find_by_id(photo_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        return _row_to_photo(row) if row else None


def exists_shas(shas: Iterable[str]) -> dict[str, int]:
    shas = list(shas)
    if not shas:
        return {}
    placeholders = ",".join("?" * len(shas))
    with connect() as c:
        rows = c.execute(
            f"SELECT id, sha256 FROM photos WHERE sha256 IN ({placeholders})",
            shas,
        ).fetchall()
        return {r["sha256"]: r["id"] for r in rows}


def list_photos(cursor: str | None, limit: int) -> tuple[list[dict], str | None]:
    limit = max(1, min(limit, 200))
    with connect() as c:
        if cursor:
            uploaded_at, last_id = cursor.split("|", 1)
            rows = c.execute(
                """
                SELECT * FROM photos
                WHERE (uploaded_at, id) < (?, ?)
                ORDER BY uploaded_at DESC, id DESC
                LIMIT ?
                """,
                (uploaded_at, int(last_id), limit + 1),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT * FROM photos ORDER BY uploaded_at DESC, id DESC LIMIT ?",
                (limit + 1,),
            ).fetchall()
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if has_more and rows:
        tail = rows[-1]
        next_cursor = f"{tail['uploaded_at']}|{tail['id']}"
    return [_row_to_photo(r) for r in rows], next_cursor


def update_par(photo_id: int, par_url: str, par_expires_at: str) -> None:
    with connect() as c:
        c.execute(
            "UPDATE photos SET par_url = ?, par_expires_at = ? WHERE id = ?",
            (par_url, par_expires_at, photo_id),
        )


def delete_photo(photo_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        if not row:
            return None
        c.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
        return _row_to_photo(row)


def all_photos_for_dedup() -> list[dict]:
    with connect() as c:
        rows = c.execute(
            """
            SELECT * FROM photos
            ORDER BY size_bytes, LOWER(original_filename), sha256, id
            """
        ).fetchall()
        return [_row_to_photo(r) for r in rows]


def _row_to_pending(row: sqlite3.Row) -> dict:
    return {
        "upload_id": row["upload_id"],
        "sha256": row["sha256"],
        "size_bytes": row["size_bytes"],
        "original_filename": row["original_filename"],
        "rel_path": row["rel_path"],
        "content_type": row["content_type"],
        "object_name": row["object_name"],
        "registered_at": row["registered_at"],
        "par_expires_at": row["par_expires_at"],
    }


def register_pending(
    *,
    upload_id: str,
    sha256: str,
    size_bytes: int,
    original_filename: str,
    rel_path: str,
    content_type: str,
    object_name: str,
    par_expires_at: str,
) -> dict:
    registered_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as c:
        c.execute(
            """
            INSERT INTO pending_uploads (upload_id, sha256, size_bytes, original_filename,
                                         rel_path, content_type, object_name,
                                         registered_at, par_expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (upload_id, sha256, size_bytes, original_filename, rel_path,
             content_type, object_name, registered_at, par_expires_at),
        )
        row = c.execute(
            "SELECT * FROM pending_uploads WHERE upload_id = ?", (upload_id,)
        ).fetchone()
        return _row_to_pending(row)


def find_pending(upload_id: str) -> dict | None:
    with connect() as c:
        row = c.execute(
            "SELECT * FROM pending_uploads WHERE upload_id = ?", (upload_id,)
        ).fetchone()
        return _row_to_pending(row) if row else None


def find_pending_by_sha(sha256: str) -> dict | None:
    with connect() as c:
        row = c.execute(
            "SELECT * FROM pending_uploads WHERE sha256 = ?", (sha256,)
        ).fetchone()
        return _row_to_pending(row) if row else None


def delete_pending(upload_id: str) -> dict | None:
    with connect() as c:
        row = c.execute(
            "SELECT * FROM pending_uploads WHERE upload_id = ?", (upload_id,)
        ).fetchone()
        if not row:
            return None
        c.execute("DELETE FROM pending_uploads WHERE upload_id = ?", (upload_id,))
        return _row_to_pending(row)


def commit_pending(upload_id: str) -> dict | None:
    """Atomically move a pending upload into `photos`. Returns the new photo row."""
    uploaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as c:
        c.execute("BEGIN")
        row = c.execute(
            "SELECT * FROM pending_uploads WHERE upload_id = ?", (upload_id,)
        ).fetchone()
        if not row:
            c.execute("ROLLBACK")
            return None
        cur = c.execute(
            """
            INSERT INTO photos (sha256, size_bytes, original_filename, rel_path,
                                content_type, object_name, uploaded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (row["sha256"], row["size_bytes"], row["original_filename"],
             row["rel_path"], row["content_type"], row["object_name"], uploaded_at),
        )
        c.execute("DELETE FROM pending_uploads WHERE upload_id = ?", (upload_id,))
        photo_row = c.execute(
            "SELECT * FROM photos WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        c.execute("COMMIT")
        return _row_to_photo(photo_row)


def list_pending(older_than: str | None = None) -> list[dict]:
    with connect() as c:
        if older_than:
            rows = c.execute(
                "SELECT * FROM pending_uploads WHERE registered_at < ? ORDER BY registered_at",
                (older_than,),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT * FROM pending_uploads ORDER BY registered_at"
            ).fetchall()
        return [_row_to_pending(r) for r in rows]


def count_pending() -> int:
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM pending_uploads").fetchone()[0]
