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


def process_meeting_job(
    meeting_id: str,
    store: LocalSQLiteStore,
    transcribe_fn: Optional[Callable] = None,
    extract_fn: Callable = extract_structured,
    whisper_model: Optional[str] = None,
    extractor_mode: Optional[str] = None,
    expected_attempt: Optional[int] = None,
) -> dict:
    """Execute one meeting transcription + extraction job with persistent state transitions."""
    bundle = store.get_meeting_bundle(meeting_id)
    if bundle is None:
        raise ValueError(f"Meeting not found: {meeting_id}")
    meeting = bundle["meeting"]
    audio_path = Path(meeting["storage_path"])
    attempt = store.start_attempt(
        meeting_id, meeting["attempt_count"] if expected_attempt is None else expected_attempt,
    )
    heartbeat = store.keep_attempt_alive(meeting_id, attempt)
    preview = None
    try:
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file missing: {audio_path}")
        if transcribe_fn is None:
            # Import speech dependencies inside the attempt so setup errors mark the job failed.
            from .transcriber import transcribe_audio
            transcribe_fn = transcribe_audio
        t_res = transcribe_fn(audio_path, meeting_id, model_size=whisper_model)
        playable_dur = round(max(0.0, float(t_res["duration_sec"])), 2)
        bounded_segments = clamp_segments_to_playable_bounds(t_res["segments"], playable_dur)

        if not store.mark_extracting(meeting_id, attempt):
            return store.get_meeting_bundle(meeting_id)

        # Stage 2: Extracting
        preview = bounded_segments
        ext = extract_fn(bounded_segments, mode=extractor_mode)
        preview = None
        ext = clamp_extraction_to_playable_bounds(ext, bounded_segments, playable_dur)
        bound_errors = validate_playable_bounds(ext, bounded_segments, playable_dur)
        if bound_errors:
            raise ValueError(f"Playable bound validation failed: {bound_errors}")

        store.publish_results(meeting_id, attempt, bounded_segments, ext, playable_dur, t_res["detected_language"])
        return store.get_meeting_bundle(meeting_id)
    except Exception as exc:
        store.fail_attempt(meeting_id, attempt, f"{type(exc).__name__}: {exc}", preview)
        raise
    finally:
        heartbeat.set()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Process one meeting job in the background worker.")
    ap.add_argument("--meeting-id", required=True)
    ap.add_argument("--data-dir", type=Path, default=Path(os.environ.get("LOCAL_DATA_DIR", "./data")))
    ap.add_argument("--expected-attempt", type=int)
    ap.add_argument("--whisper-model", default=None)
    ap.add_argument("--extractor-mode", default=None)
    args = ap.parse_args(argv)

    store = get_store(args.data_dir)
    process_meeting_job(
        meeting_id=args.meeting_id,
        store=store,
        whisper_model=args.whisper_model,
        expected_attempt=args.expected_attempt,
        extractor_mode=args.extractor_mode,
    )
    print(f"Meeting {args.meeting_id} processed successfully.")


if __name__ == "__main__":
    main()
