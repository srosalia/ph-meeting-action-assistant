#!/usr/bin/env python3
"""Seed an explicitly labeled synthetic fixture meeting into a data directory for demo/review testing.

Usage:
  python3 scripts/seed_demo_fixture.py --data-dir ./data
  LOCAL_DATA_DIR=./data python3 scripts/seed_demo_fixture.py

Because both audited Philippine Senate excerpts contain 0 explicit follow-up action items,
this fixture provides two concrete proposed action items so a presenter or test can verify
Confirm/Dismiss persistence across a browser reload without altering real-recording scores.
"""
import argparse
import hashlib
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from worker.db import LocalSQLiteStore

FIXTURE_TITLE = "[FIXTURE] Synthetic Review Persistence Test"
DEFAULT_AUDIO = ROOT / "audio" / "clip1_senate_20260707_002400_002730.mp3"


def seed_labeled_action_fixture(data_dir: Path, source_audio: Path = DEFAULT_AUDIO) -> str:
    """Seed an explicitly labeled synthetic fixture meeting with 2 action items and return its meeting ID."""
    data_dir = Path(data_dir)
    store = LocalSQLiteStore(data_dir / "assistant.db")
    uploads_dir = data_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    fixture_audio = uploads_dir / "fixture_synthetic_actions.mp3"
    shutil.copyfile(source_audio, fixture_audio)
    sha = hashlib.sha256(fixture_audio.read_bytes()).hexdigest()

    mid = store.create_meeting(
        title=FIXTURE_TITLE,
        audio_filename="fixture_synthetic_actions.mp3",
        storage_path=str(fixture_audio),
        audio_sha256=sha,
        original_offset_sec=600.0,
    )
    store.update_meeting_status(
        mid,
        status="ready",
        duration_sec=210.0,
        detected_language="en",
        increment_attempt=True,
    )
    store.replace_transcript_segments(
        mid,
        [
            {
                "id": f"{mid}_seg_001",
                "speaker": "Speaker (unidentified)",
                "start_sec": 12.0,
                "end_sec": 20.0,
                "text": "The Secretariat will submit the updated monitoring report by Friday at 5:00 PM.",
            },
            {
                "id": f"{mid}_seg_002",
                "speaker": "Speaker (unidentified)",
                "start_sec": 24.0,
                "end_sec": 32.0,
                "text": "Operations will circulate the revised guidelines next Monday.",
            },
        ],
    )
    store.replace_extraction_results(
        mid,
        summary_bullets=[
            {
                "text": "Synthetic fixture meeting seeded solely to verify Confirm/Dismiss reload persistence in the UI.",
                "supporting_segment_ids": [f"{mid}_seg_001"],
                "start_sec": 12.0,
                "end_sec": 20.0,
            }
        ],
        decisions=[],
        action_items=[
            {
                "task": "Submit the updated monitoring report by Friday at 5:00 PM",
                "assignee": "The Secretariat",
                "deadline": "by Friday",
                "quote": "The Secretariat will submit the updated monitoring report by Friday at 5:00 PM.",
                "supporting_segment_ids": [f"{mid}_seg_001"],
                "start_sec": 12.0,
                "end_sec": 20.0,
            },
            {
                "task": "Circulate the revised guidelines next Monday",
                "assignee": "Operations",
                "deadline": "next Monday",
                "quote": "Operations will circulate the revised guidelines next Monday.",
                "supporting_segment_ids": [f"{mid}_seg_002"],
                "start_sec": 24.0,
                "end_sec": 32.0,
            },
        ],
    )
    return mid


def main(argv=None):
    ap = argparse.ArgumentParser(description="Seed the synthetic Confirm/Dismiss demo fixture into LOCAL_DATA_DIR.")
    ap.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ.get("LOCAL_DATA_DIR", "./data")),
        help="Target data directory containing assistant.db (default: $LOCAL_DATA_DIR or ./data)",
    )
    args = ap.parse_args(argv)
    mid = seed_labeled_action_fixture(args.data_dir)
    print(f"Seeded '{FIXTURE_TITLE}' (meeting_id={mid}) into {args.data_dir.resolve()}")


if __name__ == "__main__":
    main()
