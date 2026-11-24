#!/usr/bin/env python3
"""Background worker CLI processing a queued/retried meeting job end-to-end.

Lifecycle: queued -> transcribing -> extracting -> ready | failed.
Retries replace prior segments, summary bullets, decisions, and action items transactionally
so no duplicate records are ever created. All persisted segments and extracted evidence spans
are bounded strictly to 0 <= start_sec <= end_sec <= playable_duration_sec.
"""
import argparse
import os
from pathlib import Path
from typing import Callable, Optional

from .db import LocalSQLiteStore, get_store
from .structured_extractor import extract_structured
from .timestamps import (
    clamp_extraction_to_playable_bounds,
    clamp_segments_to_playable_bounds,
    validate_playable_bounds,
)
from .transcriber import transcribe_audio


def process_meeting_job(
    meeting_id: str,
    store: LocalSQLiteStore,
    transcribe_fn: Callable = transcribe_audio,
    extract_fn: Callable = extract_structured,
    whisper_model: Optional[str] = None,
    extractor_mode: Optional[str] = None,
) -> dict:
    """Execute one meeting transcription + extraction job with persistent state transitions."""
    bundle = store.get_meeting_bundle(meeting_id)
    if bundle is None:
        raise ValueError(f"Meeting not found: {meeting_id}")
    meeting = bundle["meeting"]
    audio_path = Path(meeting["storage_path"])
    if not audio_path.exists():
        store.update_meeting_status(meeting_id, "failed", error_message=f"Audio file missing: {audio_path}")
        raise FileNotFoundError(f"Audio file missing: {audio_path}")

    try:
        # Stage 1: Transcribing
        store.update_meeting_status(meeting_id, "transcribing", error_message=None, increment_attempt=True)
        t_res = transcribe_fn(audio_path, meeting_id, model_size=whisper_model)
        playable_dur = round(max(0.0, float(t_res["duration_sec"])), 2)
        bounded_segments = clamp_segments_to_playable_bounds(t_res["segments"], playable_dur)

        store.replace_transcript_segments(meeting_id, bounded_segments)
        store.update_meeting_status(
            meeting_id,
            "extracting",
            error_message=None,
            duration_sec=playable_dur,
            detected_language=t_res["detected_language"],
        )

        # Stage 2: Extracting
        ext = extract_fn(bounded_segments, mode=extractor_mode)
        ext = clamp_extraction_to_playable_bounds(ext, bounded_segments, playable_dur)
        bound_errors = validate_playable_bounds(ext, bounded_segments, playable_dur)
        if bound_errors:
            raise ValueError(f"Playable bound validation failed: {bound_errors}")

        store.replace_extraction_results(
            meeting_id,
            summary_bullets=ext.get("summary_bullets", []),
            decisions=ext.get("decisions", []),
            action_items=ext.get("action_items", []),
        )

        # Stage 3: Ready
        store.update_meeting_status(meeting_id, "ready", error_message=None)
        return store.get_meeting_bundle(meeting_id)
    except Exception as exc:
        store.update_meeting_status(meeting_id, "failed", error_message=f"{type(exc).__name__}: {exc}")
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description="Process one meeting job in the background worker.")
    ap.add_argument("--meeting-id", required=True)
    ap.add_argument("--data-dir", type=Path, default=Path(os.environ.get("LOCAL_DATA_DIR", "./data")))
    ap.add_argument("--whisper-model", default=None)
    ap.add_argument("--extractor-mode", default=None)
    args = ap.parse_args(argv)

    store = get_store(args.data_dir)
    process_meeting_job(
        meeting_id=args.meeting_id,
        store=store,
        whisper_model=args.whisper_model,
        extractor_mode=args.extractor_mode,
    )
    print(f"Meeting {args.meeting_id} processed successfully.")


if __name__ == "__main__":
    main()
