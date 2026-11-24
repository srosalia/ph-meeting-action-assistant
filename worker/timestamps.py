"""Timestamp conversion, playable-duration measurement, and strict span-bounding helpers."""
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional


def measure_playable_duration_sec(audio_path: Path, fallback_sec: Optional[float] = None) -> float:
    """Measure decoded playable PCM duration in seconds (distinct from MP3 container duration).

    Decodes the audio stream to 16 kHz mono 16-bit PCM via ffmpeg so encoder delay/padding
    frames are excluded, matching HTML5 <audio>.duration in Chromium.
    """
    try:
        res = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(audio_path),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "-",
            ],
            capture_output=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout:
            return round(len(res.stdout) / (2 * 16000), 2)
    except OSError:
        pass
    if fallback_sec is not None:
        return round(max(0.0, float(fallback_sec)), 2)
    raise RuntimeError(f"Could not determine playable duration for {audio_path}")


def clamp_segments_to_playable_bounds(
    segments: List[Dict[str, Any]], playable_duration_sec: float
) -> List[Dict[str, Any]]:
    """Return copies of segments clamped strictly to 0 <= start_sec <= end_sec <= playable_duration_sec."""
    dur = round(max(0.0, float(playable_duration_sec)), 2)
    bounded: List[Dict[str, Any]] = []
    for seg in segments:
        st = round(min(max(0.0, float(seg["start_sec"])), dur), 2)
        en = round(min(max(st, float(seg["end_sec"])), dur), 2)
        copy = dict(seg)
        copy["start_sec"] = st
        copy["end_sec"] = en
        bounded.append(copy)
    return bounded


def clamp_extraction_to_playable_bounds(
    result: Dict[str, Any],
    bounded_segments: List[Dict[str, Any]],
    playable_duration_sec: float,
) -> Dict[str, Any]:
    """Reconcile every emitted item's span with its bounded supporting segments within [0, playable_duration_sec]."""
    dur = round(max(0.0, float(playable_duration_sec)), 2)
    seg_map = {s["id"]: s for s in bounded_segments}
    out = dict(result)
    for group_name in ("summary_bullets", "decisions", "action_items"):
        new_items: List[Dict[str, Any]] = []
        for item in result.get(group_name, []):
            copy = dict(item)
            sids = list(copy.get("supporting_segment_ids", []))
            resolved = [seg_map[sid] for sid in sids if sid in seg_map]
            if resolved and len(resolved) == len(sids):
                st = round(min(max(0.0, float(s["start_sec"])) for s in resolved), 2)
                en = round(min(dur, max(float(s["end_sec"]) for s in resolved)), 2)
                st = min(st, dur)
                en = max(st, en)
                copy["start_sec"] = st
                copy["end_sec"] = en
            else:
                st = round(min(max(0.0, float(copy.get("start_sec", 0.0))), dur), 2)
                en = round(min(max(st, float(copy.get("end_sec", st))), dur), 2)
                copy["start_sec"] = st
                copy["end_sec"] = en
            new_items.append(copy)
        out[group_name] = new_items
    return out


def validate_playable_bounds(
    result: Dict[str, Any],
    segments: List[Dict[str, Any]],
    playable_duration_sec: float,
) -> List[str]:
    """Strictly verify 0 <= start_sec <= end_sec <= playable_duration_sec, ID resolution, and span agreement."""
    dur = round(max(0.0, float(playable_duration_sec)), 2)
    seg_map: Dict[str, Dict[str, Any]] = {}
    errors: List[str] = []

    for idx, seg in enumerate(segments):
        sid = seg.get("id")
        st = float(seg.get("start_sec", -1))
        en = float(seg.get("end_sec", -1))
        if st < 0.0 or en > dur or st > en:
            errors.append(f"segments[{idx}] ({sid}): out-of-bounds [{st}, {en}] (playable_dur={dur})")
        if sid is not None:
            seg_map[sid] = seg

    for group_name in ("summary_bullets", "decisions", "action_items"):
        for idx, item in enumerate(result.get(group_name, [])):
            sids = item.get("supporting_segment_ids", [])
            if not sids:
                errors.append(f"{group_name}[{idx}]: empty supporting_segment_ids")
                continue
            missing = [sid for sid in sids if sid not in seg_map]
            if missing:
                errors.append(f"{group_name}[{idx}]: unresolved segment_ids {missing!r}")
                continue
            st = float(item.get("start_sec", -1))
            en = float(item.get("end_sec", -1))
            if st < 0.0 or en > dur or st > en:
                errors.append(f"{group_name}[{idx}]: out-of-bounds [{st}, {en}] (playable_dur={dur})")
            exp_st = round(min(float(seg_map[sid]["start_sec"]) for sid in sids), 2)
            exp_en = round(max(float(seg_map[sid]["end_sec"]) for sid in sids), 2)
            if round(st, 2) != exp_st or round(en, 2) != exp_en:
                errors.append(
                    f"{group_name}[{idx}]: span [{st}, {en}] disagrees with supporting segments [{exp_st}, {exp_en}]"
                )
    return errors


def original_to_clip_sec(
    original_sec: float, clip_offset_sec: float, clip_duration_sec: Optional[float] = None
) -> float:
    """Convert an original-recording timestamp (seconds) to a clip-relative seek position."""
    if clip_offset_sec < 0:
        raise ValueError(f"clip_offset_sec must be >= 0, got {clip_offset_sec}")
    rel = round(float(original_sec) - float(clip_offset_sec), 2)
    if rel < 0:
        raise ValueError(f"original_sec ({original_sec}) precedes clip_offset_sec ({clip_offset_sec})")
    if clip_duration_sec is not None and rel > round(float(clip_duration_sec), 2):
        raise ValueError(f"clip-relative time ({rel}s) exceeds playable duration ({clip_duration_sec}s)")
    return rel


def clip_to_original_sec(clip_sec: float, clip_offset_sec: float) -> float:
    """Convert a clip-relative timestamp (seconds) back to original-recording time."""
    if clip_sec < 0 or clip_offset_sec < 0:
        raise ValueError("clip_sec and clip_offset_sec must be non-negative")
    return round(float(clip_sec) + float(clip_offset_sec), 2)


def format_hms(total_sec: float) -> str:
    """Format seconds as HH:MM:SS.ss."""
    if total_sec < 0:
        total_sec = 0.0
    hours = int(total_sec // 3600)
    rem = total_sec - hours * 3600
    minutes = int(rem // 60)
    seconds = rem - minutes * 60
    return f"{hours:02d}:{minutes:02d}:{seconds:05.2f}"
