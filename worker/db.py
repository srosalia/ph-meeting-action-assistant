"""Persistence layer supporting local SQLite (default dev/demo) and Supabase Postgres."""
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class LocalSQLiteStore:
    """SQLite mirror of supabase/migrations/001_initial_schema.sql for zero-credential local execution."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                  id TEXT PRIMARY KEY,
                  title TEXT NOT NULL,
                  audio_filename TEXT NOT NULL,
                  storage_path TEXT NOT NULL,
                  audio_sha256 TEXT NOT NULL,
                  duration_sec REAL,
                  original_offset_sec REAL NOT NULL DEFAULT 0,
                  status TEXT NOT NULL CHECK (status IN ('queued', 'transcribing', 'extracting', 'ready', 'failed')) DEFAULT 'queued',
                  detected_language TEXT,
                  error_message TEXT,
                  attempt_count INTEGER NOT NULL DEFAULT 0,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transcript_segments (
                  id TEXT PRIMARY KEY,
                  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                  seq_index INTEGER NOT NULL,
                  speaker TEXT NOT NULL DEFAULT 'Speaker (unidentified)',
                  start_sec REAL NOT NULL,
                  end_sec REAL NOT NULL,
                  text TEXT NOT NULL,
                  UNIQUE(meeting_id, seq_index)
                );
                CREATE TABLE IF NOT EXISTS summary_bullets (
                  id TEXT PRIMARY KEY,
                  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                  seq_index INTEGER NOT NULL,
                  text TEXT NOT NULL,
                  supporting_segment_ids TEXT NOT NULL DEFAULT '[]',
                  start_sec REAL NOT NULL,
                  end_sec REAL NOT NULL,
                  UNIQUE(meeting_id, seq_index)
                );
                CREATE TABLE IF NOT EXISTS decisions (
                  id TEXT PRIMARY KEY,
                  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                  seq_index INTEGER NOT NULL,
                  statement TEXT NOT NULL,
                  quote TEXT NOT NULL,
                  supporting_segment_ids TEXT NOT NULL DEFAULT '[]',
                  start_sec REAL NOT NULL,
                  end_sec REAL NOT NULL,
                  UNIQUE(meeting_id, seq_index)
                );
                CREATE TABLE IF NOT EXISTS action_items (
                  id TEXT PRIMARY KEY,
                  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                  seq_index INTEGER NOT NULL,
                  task TEXT NOT NULL,
                  assignee TEXT,
                  deadline TEXT,
                  quote TEXT NOT NULL,
                  supporting_segment_ids TEXT NOT NULL DEFAULT '[]',
                  start_sec REAL NOT NULL,
                  end_sec REAL NOT NULL,
                  review_status TEXT NOT NULL CHECK (review_status IN ('unreviewed', 'confirmed', 'dismissed')) DEFAULT 'unreviewed',
                  updated_at TEXT NOT NULL,
                  UNIQUE(meeting_id, seq_index)
                );
                """
            )

    def create_meeting(
        self,
        title: str,
        audio_filename: str,
        storage_path: str,
        audio_sha256: str,
        original_offset_sec: float = 0.0,
        meeting_id: Optional[str] = None,
    ) -> str:
        mid = meeting_id or str(uuid.uuid4())
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO meetings (id, title, audio_filename, storage_path, audio_sha256, original_offset_sec, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)
                """,
                (mid, title, audio_filename, storage_path, audio_sha256, float(original_offset_sec), now, now),
            )
        return mid

    def update_meeting_status(
        self,
        meeting_id: str,
        status: str,
        error_message: Optional[str] = None,
        duration_sec: Optional[float] = None,
        detected_language: Optional[str] = None,
        increment_attempt: bool = False,
    ) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            fields = ["status = ?", "error_message = ?", "updated_at = ?"]
            params: List[Any] = [status, error_message, now]
            if duration_sec is not None:
                fields.append("duration_sec = ?")
                params.append(float(duration_sec))
            if detected_language is not None:
                fields.append("detected_language = ?")
                params.append(detected_language)
            if increment_attempt:
                fields.append("attempt_count = attempt_count + 1")
            params.append(meeting_id)
            conn.execute(f"UPDATE meetings SET {', '.join(fields)} WHERE id = ?", params)

    def replace_transcript_segments(self, meeting_id: str, segments: List[Dict[str, Any]]) -> None:
        """Idempotently replace all transcript segments for a meeting in one transaction."""
        with self._connect() as conn:
            conn.execute("DELETE FROM transcript_segments WHERE meeting_id = ?", (meeting_id,))
            for idx, seg in enumerate(segments, start=1):
                conn.execute(
                    """
                    INSERT INTO transcript_segments (id, meeting_id, seq_index, speaker, start_sec, end_sec, text)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        seg["id"],
                        meeting_id,
                        idx,
                        seg.get("speaker", "Speaker (unidentified)"),
                        float(seg["start_sec"]),
                        float(seg["end_sec"]),
                        seg["text"],
                    ),
                )

    def replace_extraction_results(
        self,
        meeting_id: str,
        summary_bullets: List[Dict[str, Any]],
        decisions: List[Dict[str, Any]],
        action_items: List[Dict[str, Any]],
    ) -> None:
        """Idempotently replace summary, decisions, and action items in one transaction (no duplicates on retry)."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute("DELETE FROM summary_bullets WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM decisions WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM action_items WHERE meeting_id = ?", (meeting_id,))

            for idx, b in enumerate(summary_bullets, start=1):
                conn.execute(
                    """
                    INSERT INTO summary_bullets (id, meeting_id, seq_index, text, supporting_segment_ids, start_sec, end_sec)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        meeting_id,
                        idx,
                        b["text"],
                        json.dumps(b["supporting_segment_ids"]),
                        float(b["start_sec"]),
                        float(b["end_sec"]),
                    ),
                )
            for idx, d in enumerate(decisions, start=1):
                conn.execute(
                    """
                    INSERT INTO decisions (id, meeting_id, seq_index, statement, quote, supporting_segment_ids, start_sec, end_sec)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        meeting_id,
                        idx,
                        d["statement"],
                        d["quote"],
                        json.dumps(d["supporting_segment_ids"]),
                        float(d["start_sec"]),
                        float(d["end_sec"]),
                    ),
                )
            for idx, a in enumerate(action_items, start=1):
                conn.execute(
                    """
                    INSERT INTO action_items (id, meeting_id, seq_index, task, assignee, deadline, quote, supporting_segment_ids, start_sec, end_sec, review_status, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unreviewed', ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        meeting_id,
                        idx,
                        a["task"],
                        a.get("assignee"),
                        a.get("deadline"),
                        a["quote"],
                        json.dumps(a["supporting_segment_ids"]),
                        float(a["start_sec"]),
                        float(a["end_sec"]),
                        now,
                    ),
                )

    def get_meeting_bundle(self, meeting_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            if row is None:
                return None
            meeting = dict(row)
            segs = [dict(r) for r in conn.execute("SELECT * FROM transcript_segments WHERE meeting_id = ? ORDER BY seq_index", (meeting_id,))]
            bullets = [dict(r) for r in conn.execute("SELECT * FROM summary_bullets WHERE meeting_id = ? ORDER BY seq_index", (meeting_id,))]
            decs = [dict(r) for r in conn.execute("SELECT * FROM decisions WHERE meeting_id = ? ORDER BY seq_index", (meeting_id,))]
            acts = [dict(r) for r in conn.execute("SELECT * FROM action_items WHERE meeting_id = ? ORDER BY seq_index", (meeting_id,))]
            for group in (bullets, decs, acts):
                for item in group:
                    item["supporting_segment_ids"] = json.loads(item["supporting_segment_ids"])
            return {
                "meeting": meeting,
                "segments": segs,
                "summary_bullets": bullets,
                "decisions": decs,
                "action_items": acts,
            }

    def update_action_review_status(self, action_id: str, review_status: str) -> bool:
        if review_status not in ("unreviewed", "confirmed", "dismissed"):
            raise ValueError(f"Invalid review_status: {review_status}")
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE action_items SET review_status = ?, updated_at = ? WHERE id = ?",
                (review_status, now, action_id),
            )
            return cur.rowcount > 0


def get_store(data_dir: Optional[Path] = None) -> LocalSQLiteStore:
    base = data_dir or Path(os.environ.get("LOCAL_DATA_DIR", "./data"))
    return LocalSQLiteStore(base / "assistant.db")
