"""Persistence layer supporting local SQLite (default dev/demo) and Supabase Postgres."""
import json
import logging
import os
import sqlite3
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from threading import Event, Thread
from pathlib import Path
from typing import Any, Dict, List, Optional


HEARTBEAT_SECONDS = 30
ATTEMPT_TIMEOUT = timedelta(minutes=5)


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
                CREATE TABLE IF NOT EXISTS archived_action_reviews (
                  action_id TEXT PRIMARY KEY,
                  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                  action_json TEXT NOT NULL,
                  evidence_json TEXT NOT NULL,
                  archived_at TEXT NOT NULL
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

    def recover_interrupted(self) -> None:
        """Expire abandoned jobs on a web refresh. Never restart processing automatically."""
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            # Consume an expired queue slot too, so a delayed worker cannot claim its retry.
            conn.execute(
                """UPDATE meetings SET status='failed', updated_at=?,
                          attempt_count=attempt_count + (status='queued'),
                          error_message='Processing was interrupted. Retry the job to continue.'
                   WHERE status IN ('queued','transcribing','extracting') AND updated_at < ?""",
                (now.isoformat(), (now - ATTEMPT_TIMEOUT).isoformat()),
            )

    def keep_attempt_alive(self, meeting_id: str, attempt: int) -> Event:
        stopped = Event()

        def renew():
            while not stopped.wait(HEARTBEAT_SECONDS):
                try:
                    with self._connect() as conn:
                        result = conn.execute(
                            """UPDATE meetings SET updated_at=? WHERE id=? AND attempt_count=?
                               AND status IN ('transcribing','extracting')""",
                            (utc_now_iso(), meeting_id, attempt),
                        )
                        if not result.rowcount:
                            return
                except sqlite3.OperationalError:
                    logging.exception("Could not renew meeting attempt")

        Thread(target=renew, daemon=True).start()
        return stopped

    def queue_attempt(self, meeting_id: str, reprocess: bool, expected_attempt: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE meetings SET status='queued', error_message=NULL, updated_at=?
                   WHERE id=? AND status=? AND attempt_count=?""",
                (utc_now_iso(), meeting_id, "ready" if reprocess else "failed", expected_attempt),
            )
            return bool(cur.rowcount)

    def start_attempt(self, meeting_id: str, expected_attempt: int) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE meetings SET status='transcribing', attempt_count=attempt_count+1,
                   error_message=NULL, updated_at=? WHERE id=? AND attempt_count=?""",
                (utc_now_iso(), meeting_id, expected_attempt),
            )
            if not cur.rowcount:
                raise ValueError("Meeting attempt has already changed")
            return expected_attempt + 1

    def mark_extracting(self, meeting_id: str, attempt: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE meetings SET status='extracting', updated_at=?
                   WHERE id=? AND attempt_count=? AND status='transcribing'""",
                (utc_now_iso(), meeting_id, attempt),
            )
            return bool(cur.rowcount)

    def fail_attempt(self, meeting_id, attempt, error, preview=None):
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE meetings SET status='failed', error_message=?, updated_at=?
                   WHERE id=? AND attempt_count=? AND status IN ('transcribing','extracting')""",
                (error, utc_now_iso(), meeting_id, attempt),
            )
            # A first extraction failure may show a transcript-only preview. Never overwrite
            # a published bundle or a newer worker's result with an incomplete attempt.
            if cur.rowcount and attempt == 1 and preview is not None:
                self._replace_segments(conn, meeting_id, preview)

    def publish_results(self, meeting_id, attempt, segments, extraction, duration_sec, detected_language):
        """Publish a single validated transcript and its evidence, including playback metadata."""
        with self._connect() as conn:
            cur = conn.execute(
                """UPDATE meetings SET status='ready', error_message=NULL, duration_sec=?,
                   detected_language=?, updated_at=?
                   WHERE id=? AND attempt_count=? AND status='extracting'""",
                (duration_sec, detected_language, utc_now_iso(), meeting_id, attempt),
            )
            if not cur.rowcount:
                return
            actions = extraction.get("action_items", [])
            reviews = self._match_reviews(conn, meeting_id, segments, actions)
            self._replace_segments(conn, meeting_id, segments)
            self._replace_extraction(
                conn, meeting_id, extraction.get("summary_bullets", []),
                extraction.get("decisions", []), actions, reviews,
            )

    @staticmethod
    def _match_reviews(conn, meeting_id, segments, actions):
        """Only carry a review across a unique, exact match of the task and its cited speech."""
        previous = [dict(row) for row in conn.execute(
            "SELECT * FROM action_items WHERE meeting_id = ?", (meeting_id,)
        )]
        if not previous:
            return {}
        old_segments = {r["id"]: dict(r) for r in conn.execute(
            "SELECT * FROM transcript_segments WHERE meeting_id = ?", (meeting_id,)
        )}
        new_segments = {s["id"]: s for s in segments}

        def key(action, source):
            # Segment IDs are positional. The words, speaker and timing must still agree.
            evidence = []
            for sid in action["supporting_segment_ids"]:
                if sid not in source:
                    return None
                seg = source[sid]
                evidence.append((seg["text"], seg.get("speaker", "Speaker (unidentified)"),
                                 seg["start_sec"], seg["end_sec"]))
            return (action["task"], action.get("assignee"), action.get("deadline"),
                    action["quote"], tuple(evidence))

        for old in previous:
            old["supporting_segment_ids"] = json.loads(old["supporting_segment_ids"])
        old_keys = [key(a, old_segments) for a in previous]
        new_keys = [key(a, new_segments) for a in actions]
        old_counts, new_counts = Counter(old_keys), Counter(new_keys)
        matched = {}
        for old, identity in zip(previous, old_keys):
            if identity is not None and old_counts[identity] == new_counts[identity] == 1:
                matched[identity] = old
            elif old["review_status"] != "unreviewed":
                cited = [old_segments.get(sid) for sid in old["supporting_segment_ids"]]
                conn.execute(
                    """INSERT INTO archived_action_reviews
                       (action_id, meeting_id, action_json, evidence_json, archived_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (old["id"], meeting_id, json.dumps(old), json.dumps(cited), utc_now_iso()),
                )
        return {i: matched[k] for i, k in enumerate(new_keys, 1) if k in matched}

    def replace_transcript_segments(self, meeting_id: str, segments: List[Dict[str, Any]]) -> None:
        """Idempotently replace all transcript segments for a meeting in one transaction."""
        with self._connect() as conn:
            self._replace_segments(conn, meeting_id, segments)

    @staticmethod
    def _replace_segments(conn, meeting_id, segments):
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
        with self._connect() as conn:
            self._replace_extraction(conn, meeting_id, summary_bullets, decisions, action_items)

    @staticmethod
    def _replace_extraction(conn, meeting_id, summary_bullets, decisions, action_items, reviews=None):
        now = utc_now_iso()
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
            prior = (reviews or {}).get(idx)
            conn.execute(
                """
                INSERT INTO action_items (id, meeting_id, seq_index, task, assignee, deadline, quote, supporting_segment_ids, start_sec, end_sec, review_status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    prior["id"] if prior else str(uuid.uuid4()),
                    meeting_id,
                    idx,
                    a["task"],
                    a.get("assignee"),
                    a.get("deadline"),
                    a["quote"],
                    json.dumps(a["supporting_segment_ids"]),
                    float(a["start_sec"]),
                    float(a["end_sec"]),
                    prior["review_status"] if prior else "unreviewed",
                    prior["updated_at"] if prior else now,
                ),
            )

    def get_meeting_bundle(self, meeting_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            # SQLite does not open a read transaction for SELECT automatically.
            conn.execute("BEGIN")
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

    def get_review_history(self, meeting_id: str) -> List[Dict[str, Any]]:
        """Return retired reviews with the evidence as it appeared at the time."""
        with self._connect() as conn:
            return [
                {"action": json.loads(r["action_json"]), "segments": json.loads(r["evidence_json"]),
                 "archived_at": r["archived_at"]}
                for r in conn.execute(
                    "SELECT * FROM archived_action_reviews WHERE meeting_id=? ORDER BY archived_at",
                    (meeting_id,),
                )
            ]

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
