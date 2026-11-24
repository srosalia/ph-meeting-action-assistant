"""Live end-to-end HTTP upload-to-review integration test (Next.js production server + real local Whisper worker).

Tolerance policy for live ASR runs:
  Fresh faster-whisper runs can vary slightly in segment count and segment boundaries across CPUs/builds
  (for example, 28 segments starting at 175.04s vs. 39 segments starting at 176.54s on Clip 1).
  Therefore this live test does NOT assert a frozen segment count or exact frozen seek label.
  Instead it verifies:
    - Real Clip 1 upload (offset=1440s) -> 202 queued -> ready via the real local faster-whisper worker.
    - Expected extraction: 1 procedural decision retaining 'five minutes', 0 action items, >= 2 summary bullets.
    - Strict playable duration bounds (0 <= start_sec <= end_sec <= playable_duration_sec) and segment-ID agreement.
    - Evidence span matches the known five-minute ruling passage [176.54, 198.66] within +/- 10.0s boundary
      tolerance and quotes the ruling passage (an unrelated passage fails the same check).
    - Working HTTP 206 Partial Content audio range streaming.
    - Fixture-backed Confirm/Dismiss persistence across reload on two distinct action items.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.seed_demo_fixture import seed_labeled_action_fixture
from worker.timestamps import clip_to_original_sec, validate_playable_bounds

WEB_DIR = ROOT / "web"
NEXT_BIN = WEB_DIR / "node_modules" / ".bin" / "next"
CLIP1_PATH = ROOT / "audio" / "clip1_senate_20260707_002400_002730.mp3"
PORT = 3021
BASE_URL = f"http://127.0.0.1:{PORT}"

# Documented ruling passage window for Clip 1 (July 7 five-minute speaking limit ruling)
KNOWN_RULING_START_SEC = 176.54
KNOWN_RULING_END_SEC = 198.66
LIVE_BOUNDARY_TOLERANCE_SEC = 10.0


def verify_five_minute_ruling_passage(decision: dict) -> None:
    """Assert decision evidence points to the five-minute ruling passage within documented ASR tolerance.

    Raises AssertionError if the span points to an unrelated passage or lacks ruling support.
    """
    st = float(decision["start_sec"])
    en = float(decision["end_sec"])
    if not (
        KNOWN_RULING_START_SEC - LIVE_BOUNDARY_TOLERANCE_SEC <= st <= KNOWN_RULING_START_SEC + LIVE_BOUNDARY_TOLERANCE_SEC
    ):
        raise AssertionError(
            f"Decision start_sec={st} outside ruling window "
            f"[{KNOWN_RULING_START_SEC - LIVE_BOUNDARY_TOLERANCE_SEC}, {KNOWN_RULING_START_SEC + LIVE_BOUNDARY_TOLERANCE_SEC}]"
        )
    if not (
        KNOWN_RULING_END_SEC - LIVE_BOUNDARY_TOLERANCE_SEC <= en <= KNOWN_RULING_END_SEC + LIVE_BOUNDARY_TOLERANCE_SEC
    ):
        raise AssertionError(
            f"Decision end_sec={en} outside ruling window "
            f"[{KNOWN_RULING_END_SEC - LIVE_BOUNDARY_TOLERANCE_SEC}, {KNOWN_RULING_END_SEC + LIVE_BOUNDARY_TOLERANCE_SEC}]"
        )
    quote_l = (decision.get("quote") or "").lower()
    if not ("five minutes" in quote_l or "5 minutes" in quote_l or "bind" in quote_l or "hold you" in quote_l):
        raise AssertionError(f"Decision quote does not support the five-minute ruling: {decision.get('quote')!r}")


def build_multipart(fields: dict, file_field: str, file_path: Path):
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    body = bytearray()
    for k, v in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode())
        body.extend(f"{v}\r\n".encode())
    body.extend(f"--{boundary}\r\n".encode())
    body.extend(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{file_path.name}"\r\n'.encode()
    )
    body.extend(b"Content-Type: audio/mpeg\r\n\r\n")
    body.extend(file_path.read_bytes())
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    return bytes(body), f"multipart/form-data; boundary={boundary}"


class TestUploadToReviewIntegration(unittest.TestCase):
    """REAL (non-mocked) live HTTP integration test: Next.js API -> real faster-whisper -> extractor -> review persistence."""

    def test_unrelated_passage_fails_ruling_evidence_check(self):
        """Sanity check: linking the ruling to an unrelated passage (e.g. 27.2-37.06s) MUST fail."""
        unrelated = {
            "statement": "Enforce the five minutes speaking limit as a procedural ruling.",
            "quote": "The Honorable Defensor is recognized. You may proceed, sir.",
            "start_sec": 27.2,
            "end_sec": 37.06,
        }
        with self.assertRaises(AssertionError):
            verify_five_minute_ruling_passage(unrelated)

    def test_real_clip1_upload_evidence_and_fixture_review_persistence(self):
        self.assertTrue(CLIP1_PATH.exists(), f"Missing real audio clip: {CLIP1_PATH}")
        self.assertTrue(NEXT_BIN.exists(), f"Missing Next.js binary: {NEXT_BIN}")
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            env = {
                **os.environ,
                "LOCAL_DATA_DIR": str(data_dir),
                "WHISPER_MODEL": "small",
                "EXTRACTOR_MODE": "local",
                "PORT": str(PORT),
            }
            server = subprocess.Popen(
                [str(NEXT_BIN), "start", "-p", str(PORT), "-H", "127.0.0.1"],
                cwd=str(WEB_DIR),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                ready = False
                for _ in range(40):
                    try:
                        with urllib.request.urlopen(f"{BASE_URL}/api/meetings", timeout=2) as r:
                            if r.status == 200:
                                ready = True
                                break
                    except Exception:
                        time.sleep(0.3)
                self.assertTrue(ready, "Next.js server failed to start")

                # =====================================================================
                # PART A: REAL UPLOAD-TO-EVIDENCE (real Clip 1 + real faster-whisper)
                # =====================================================================
                payload, ctype = build_multipart(
                    {"title": "Senate Trial Clip 1 (Live E2E)", "original_offset_sec": "1440"},
                    "file",
                    CLIP1_PATH,
                )
                req = urllib.request.Request(
                    f"{BASE_URL}/api/meetings",
                    data=payload,
                    headers={"Content-Type": ctype},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=15) as r:
                        self.assertEqual(r.status, 202)
                        created = json.loads(r.read().decode("utf-8"))
                except urllib.error.HTTPError as e:
                    self.fail(f"POST /api/meetings failed with {e.code}: {e.read().decode('utf-8', errors='ignore')}")

                mid = created["meeting"]["id"]
                self.assertEqual(created["meeting"]["status"], "queued")
                self.assertEqual(created["meeting"]["original_offset_sec"], 1440.0)

                bundle = None
                for _ in range(120):
                    with urllib.request.urlopen(f"{BASE_URL}/api/meetings/{mid}", timeout=5) as r:
                        bundle = json.loads(r.read().decode("utf-8"))
                    st = bundle["meeting"]["status"]
                    if st == "ready":
                        break
                    if st == "failed":
                        self.fail(f"Background job failed: {bundle['meeting'].get('error_message')}")
                    time.sleep(2.0)

                self.assertIsNotNone(bundle)
                self.assertEqual(bundle["meeting"]["status"], "ready")
                playable_dur = float(bundle["meeting"]["duration_sec"])
                self.assertAlmostEqual(playable_dur, 210.0, delta=0.5)
                self.assertGreater(len(bundle["segments"]), 0)
                self.assertEqual(len(bundle["decisions"]), 1)
                self.assertEqual(len(bundle["action_items"]), 0)
                self.assertGreaterEqual(len(bundle["summary_bullets"]), 2)

                # Strict playable-bound & segment-ID agreement verification across ALL emitted items
                bound_errs = validate_playable_bounds(bundle, bundle["segments"], playable_dur)
                self.assertEqual(bound_errs, [], f"Playable bound errors: {bound_errs}")

                # Verify decision statement retains 'five minutes' and points to the known ruling passage
                dec = bundle["decisions"][0]
                self.assertIn("five minutes", dec["statement"].lower())
                verify_five_minute_ruling_passage(dec)
                expected_orig_sec = clip_to_original_sec(dec["start_sec"], bundle["meeting"]["original_offset_sec"])
                self.assertAlmostEqual(expected_orig_sec, dec["start_sec"] + 1440.0, places=2)

                # Verify HTTP 206 Range audio streaming for click-to-seek playback
                a_req = urllib.request.Request(
                    f"{BASE_URL}/api/meetings/{mid}/audio",
                    headers={"Range": "bytes=0-1023"},
                )
                with urllib.request.urlopen(a_req, timeout=5) as r:
                    self.assertEqual(r.status, 206)
                    self.assertEqual(len(r.read()), 1024)

                # Verify Next.js HTML UI renders cleanly
                with urllib.request.urlopen(f"{BASE_URL}/", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    html = r.read().decode("utf-8")
                    self.assertIn("Philippine Meeting", html)

                print(
                    f"[REAL UPLOAD-TO-EVIDENCE PASS] Clip 1 uploaded -> queued (202) -> ready | "
                    f"segments={len(bundle['segments'])}, playable_dur={playable_dur:.2f}s, "
                    f"decisions=1 ({dec['start_sec']:.2f}-{dec['end_sec']:.2f}s / orig {expected_orig_sec:.2f}s), "
                    f"actions=0, summary={len(bundle['summary_bullets'])}, audio_range_206=OK"
                )

                # =====================================================================
                # PART B: FIXTURE-BACKED CONFIRM/DISMISS RELOAD PERSISTENCE
                # =====================================================================
                fid = seed_labeled_action_fixture(data_dir)
                with urllib.request.urlopen(f"{BASE_URL}/api/meetings/{fid}", timeout=5) as r:
                    f_bundle = json.loads(r.read().decode("utf-8"))
                self.assertEqual(len(f_bundle["action_items"]), 2)
                act1_id = f_bundle["action_items"][0]["id"]
                act2_id = f_bundle["action_items"][1]["id"]

                for aid, status in [(act1_id, "confirmed"), (act2_id, "dismissed")]:
                    p_req = urllib.request.Request(
                        f"{BASE_URL}/api/actions/{aid}",
                        data=json.dumps({"review_status": status}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="PATCH",
                    )
                    with urllib.request.urlopen(p_req, timeout=5) as r:
                        self.assertEqual(r.status, 200)

                # Reload meeting (simulating page refresh) and assert both choices persisted
                with urllib.request.urlopen(f"{BASE_URL}/api/meetings/{fid}", timeout=5) as r:
                    reloaded = json.loads(r.read().decode("utf-8"))
                by_id = {a["id"]: a["review_status"] for a in reloaded["action_items"]}
                self.assertEqual(by_id[act1_id], "confirmed")
                self.assertEqual(by_id[act2_id], "dismissed")

                print(
                    f"[FIXTURE REVIEW PERSISTENCE PASS] Synthetic fixture action statuses persisted across reload: "
                    f"action_1={by_id[act1_id]}, action_2={by_id[act2_id]}"
                )
            finally:
                try:
                    os.killpg(os.getpgid(server.pid), signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(server.pid), signal.SIGKILL)
                    except ProcessLookupError:
                        pass


if __name__ == "__main__":
    unittest.main()
