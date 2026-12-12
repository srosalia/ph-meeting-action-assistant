"""Synthetic retry regression tests. No audio decoding or network access required."""
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from worker.db import get_store
from worker.pipeline import process_meeting_job

BRIDGE = Path(__file__).resolve().parents[1] / "worker" / "api_bridge.py"


def transcript(version="original", text="Send the report.", duration=12):
    def transcribe(*args, **kwargs):
        return {
            "duration_sec": duration, "detected_language": "en",
            "segments": [
                {"id": version + "-1", "text": text, "start_sec": 1, "end_sec": 3},
                {"id": version + "-2", "text": "Call the team.", "start_sec": 4, "end_sec": 6},
            ],
        }
    return transcribe


def extract(segments, mode):
    def cite(i):
        return {"supporting_segment_ids": [segments[i]["id"]], "quote": segments[i]["text"]}
    return {
        "summary_bullets": [{"text": "Next steps", **cite(0)}],
        "decisions": [{"statement": "Contact the team", **cite(1)}],
        "action_items": [{"task": "Send report", **cite(0)}, {"task": "Call", **cite(1)}],
    }


class ReprocessingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        audio = self.folder / "synthetic.wav"
        audio.write_bytes(b"synthetic")
        self.mid = get_store(self.folder).create_meeting("Test", audio.name, str(audio), "a" * 64)
        items = self.process()["action_items"]
        for item, status in zip(items, ("confirmed", "dismissed")):
            self.assertTrue(get_store(self.folder).update_action_review_status(item["id"], status))
        self.original = self.read()

    def process(self, transcribe=transcript(), extractor=extract):
        return process_meeting_job(self.mid, get_store(self.folder), transcribe, extractor, extractor_mode="local")

    def read(self):
        return get_store(self.folder).get_meeting_bundle(self.mid)

    def test_failure_after_transcription_preserves_every_citation_on_reopen(self):
        def fail(segments, mode):
            raise RuntimeError("extraction interrupted")

        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.process(transcript("changed", duration=20), fail)
        saved = self.read()
        self.assertEqual(saved["meeting"]["status"], "failed")
        ids = {s["id"] for s in saved["segments"]}
        for group in ("summary_bullets", "decisions", "action_items"):
            for item in saved[group]:
                self.assertTrue(set(item["supporting_segment_ids"]) <= ids)
            self.assertEqual(saved[group], self.original[group])
        self.assertEqual(saved["meeting"]["duration_sec"], 12)
        self.assertEqual(saved["segments"], self.original["segments"])

    def test_stale_success_and_failure_cannot_overwrite_a_newer_attempt(self):
        for stale_failure in (False, True):
            entered, release = Event(), Event()

            def slow(segments, mode):
                entered.set()
                if not release.wait(10):
                    raise TimeoutError("new attempt did not finish")
                if stale_failure:
                    raise RuntimeError("late failure")
                return extract(segments, mode)

            with self.subTest(stale_failure=stale_failure), ThreadPoolExecutor(1) as pool:
                old = pool.submit(self.process, transcript("old", "Old task."), slow)
                try:
                    self.assertTrue(entered.wait(5))
                    newer = self.process(transcript("new", "New task."))
                    self.assertEqual(newer["meeting"]["status"], "ready")
                    self.assertEqual(newer["segments"][0]["text"], "New task.")
                finally:
                    release.set()
                if stale_failure:
                    with self.assertRaisesRegex(RuntimeError, "late failure"):
                        old.result()
                else:
                    old.result()
                self.assertEqual(self.read(), newer)

    def test_exact_reviews_survive_reordering_and_new_segment_ids(self):
        def reversed_items(segments, mode):
            result = extract(segments, mode)
            result["action_items"].reverse()
            return result

        self.process(transcript("renumbered"), reversed_items)
        items = self.read()["action_items"]
        self.assertEqual([a["review_status"] for a in items], ["dismissed", "confirmed"])
        self.assertEqual([a["id"] for a in items], [a["id"] for a in reversed(self.original["action_items"])])
        self.assertEqual(items[0]["supporting_segment_ids"], ["renumbered-2"])

    def bridge(self, command):
        output = subprocess.check_output([
            sys.executable, str(BRIDGE), "--data-dir", str(self.folder), command,
            "--meeting-id", self.mid,
        ], text=True)
        return json.loads(output)

    def test_changed_speech_requires_review_and_keeps_the_previous_evidence(self):
        def same_proposal(segments, mode):
            result = extract(segments, mode)
            result["action_items"][0]["quote"] = "Send the report."
            return result

        self.process(transcript(text="Send the report. Wait for approval."), same_proposal)
        items = self.bridge("get")["action_items"]
        self.assertEqual([a["review_status"] for a in items], ["unreviewed", "dismissed"])
        self.assertNotEqual(items[0]["id"], self.original["action_items"][0]["id"])
        history = self.bridge("history")["reviews"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["action"], self.original["action_items"][0])
        self.assertEqual(history[0]["segments"], [self.original["segments"][0]])

    def test_only_one_explicit_reprocess_can_queue_a_ready_meeting(self):
        self.assertIn("error", self.bridge("retry"))
        self.assertEqual(self.read(), self.original)
        self.assertEqual(self.bridge("reprocess")["meeting"]["status"], "queued")
        self.assertIn("error", self.bridge("reprocess"))
        self.assertIn("error", self.bridge("retry"))
        self.assertEqual(self.read()["action_items"], self.original["action_items"])

    def test_late_write_error_rolls_back_the_entire_publication(self):
        def incomplete(segments, mode):
            result = extract(segments, mode)
            del result["action_items"][-1]["task"]
            return result

        with self.assertRaises(KeyError):
            self.process(transcript("new", "Another task.", duration=25), incomplete)
        saved = self.read()
        self.assertEqual(saved["meeting"]["status"], "failed")
        for field in ("segments", "summary_bullets", "decisions", "action_items"):
            self.assertEqual(saved[field], self.original[field])
        self.assertEqual(self.bridge("history")["reviews"], [])
        self.assertEqual(self.bridge("retry")["meeting"]["status"], "queued")

    def test_expired_attempts_become_retryable_without_losing_the_previous_review(self):
        import sqlite3

        for stage in ("queued", "transcribing", "extracting"):
            with self.subTest(stage=stage):
                queued = self.bridge("reprocess")["meeting"]
                store = get_store(self.folder)
                if stage != "queued":
                    attempt = store.start_attempt(self.mid, queued["attempt_count"])
                    if stage == "extracting":
                        store.mark_extracting(self.mid, attempt)
                self.assertEqual(self.bridge("get")["meeting"]["status"], stage)
                self.assertIn("error", self.bridge("retry"))
                # Simulate the worker exiting and the clock moving beyond the recovery window.
                with sqlite3.connect(self.folder / "assistant.db") as conn:
                    conn.execute("UPDATE meetings SET updated_at='2000-01-01T00:00:00+00:00' WHERE id=?", (self.mid,))
                saved = self.bridge("get")
                self.assertEqual(saved["meeting"]["status"], "failed")
                self.assertIn("interrupted", saved["meeting"]["error_message"])
                self.assertEqual(saved["action_items"], self.original["action_items"])
                self.assertEqual(saved["segments"], self.original["segments"])
                retry = self.bridge("retry")["meeting"]
                self.assertEqual(retry["status"], "queued")
                with self.assertRaises(ValueError):
                    store.start_attempt(self.mid, queued["attempt_count"])
                self.assertEqual(self.process()["meeting"]["status"], "ready")

    def test_live_worker_renews_during_slow_transcription(self):
        import time
        from unittest.mock import patch

        entered = Event()
        release = Event()

        def slow(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise RuntimeError("Test timed out")
            return transcript()(*args, **kwargs)

        with patch("worker.db.HEARTBEAT_SECONDS", 0.02), ThreadPoolExecutor(1) as pool:
            job = pool.submit(self.process, slow)
            try:
                self.assertTrue(entered.wait(5))
                first = self.read()["meeting"]["updated_at"]
                deadline = time.monotonic() + 3
                while self.read()["meeting"]["updated_at"] == first:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)
                self.assertEqual(self.bridge("get")["meeting"]["status"], "transcribing")
                self.assertIn("error", self.bridge("retry"))
            finally:
                release.set()
            self.assertEqual(job.result()["meeting"]["status"], "ready")
