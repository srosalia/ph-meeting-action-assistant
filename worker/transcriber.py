"""Local multilingual Whisper transcriber using faster-whisper (ctranslate2).

Uses multilingual=True (per-window language detection) plus a general code-switching gap-recovery
pass: if a 30-second window detected as one language leaves a non-silent gap >= 8.0s (common when
a speaker switches from Filipino to English mid-window), the gap slice is re-decoded with language='en'
and merged chronologically. All emitted segments are clamped strictly to decoded playable duration.
"""
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
from faster_whisper import WhisperModel

from .timestamps import clamp_segments_to_playable_bounds, measure_playable_duration_sec

_MODEL_CACHE: Dict[Tuple[str, str, str], WhisperModel] = {}


def get_whisper_model(
    model_size: Optional[str] = None,
    device: Optional[str] = None,
    compute_type: Optional[str] = None,
) -> WhisperModel:
    m_size = model_size or os.environ.get("WHISPER_MODEL", "small")
    dev = device or os.environ.get("WHISPER_DEVICE", "cpu")
    ctype = compute_type or os.environ.get("WHISPER_COMPUTE_TYPE", "int8")
    key = (m_size, dev, ctype)
    if key not in _MODEL_CACHE:
        _MODEL_CACHE[key] = WhisperModel(m_size, device=dev, compute_type=ctype)
    return _MODEL_CACHE[key]


def _extract_pcm_rms(audio_path: Path, start_sec: float, duration_sec: float) -> float:
    """Measure RMS energy of an audio slice using ffmpeg to distinguish real speech from silence."""
    cmd = [
        "ffmpeg", "-v", "error",
        "-ss", f"{start_sec:.2f}",
        "-i", str(audio_path),
        "-t", f"{duration_sec:.2f}",
        "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, check=False)
    if res.returncode != 0 or not res.stdout:
        return 0.0
    samples = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples * samples)))


def _recover_speech_gaps(
    model: WhisperModel,
    audio_path: Path,
    raw_segments: List[Dict[str, Any]],
    duration_sec: float,
    min_gap_sec: float = 8.0,
    min_rms: float = 0.004,
) -> List[Dict[str, Any]]:
    """Re-decode any non-silent gap >= min_gap_sec where multilingual window decoding dropped speech."""
    gaps: List[Tuple[float, float]] = []
    prev_end = 0.0
    for seg in raw_segments:
        if seg["start_sec"] - prev_end >= min_gap_sec:
            gaps.append((prev_end, seg["start_sec"]))
        prev_end = max(prev_end, seg["end_sec"])
    if duration_sec - prev_end >= min_gap_sec:
        gaps.append((prev_end, duration_sec))

    if not gaps:
        return raw_segments

    recovered: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        for g_idx, (g_start, g_end) in enumerate(gaps):
            g_dur = g_end - g_start
            if _extract_pcm_rms(audio_path, g_start, g_dur) < min_rms:
                continue
            slice_path = Path(td) / f"gap_{g_idx}.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-ss", f"{g_start:.2f}",
                    "-i", str(audio_path),
                    "-t", f"{g_dur:.2f}",
                    "-ac", "1", "-ar", "16000", str(slice_path),
                ],
                check=True,
            )
            g_segs, _ = model.transcribe(
                str(slice_path),
                task="transcribe",
                language="en",
                vad_filter=False,
                condition_on_previous_text=False,
                beam_size=5,
            )
            for s in g_segs:
                txt = s.text.strip()
                if not txt:
                    continue
                abs_start = round(g_start + float(s.start), 2)
                abs_end = round(min(g_end, g_start + float(s.end)), 2)
                if abs_end > abs_start:
                    recovered.append({
                        "speaker": "Speaker (unidentified)",
                        "start_sec": abs_start,
                        "end_sec": abs_end,
                        "text": txt,
                    })

    merged = raw_segments + recovered
    merged.sort(key=lambda x: (x["start_sec"], x["end_sec"]))
    return merged


def transcribe_audio(
    audio_path: Path,
    meeting_id: str,
    model_size: Optional[str] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """Transcribe an audio file preserving Filipino & English as spoken, bounded to playable duration."""
    lang = language if language is not None else (os.environ.get("WHISPER_LANGUAGE") or None)
    model = get_whisper_model(model_size=model_size)
    raw_iter, info = model.transcribe(
        str(audio_path),
        task="transcribe",
        language=lang,
        multilingual=(lang is None),
        vad_filter=False,
        condition_on_previous_text=False,
        beam_size=5,
    )
    playable_dur = measure_playable_duration_sec(audio_path, fallback_sec=float(info.duration))

    raw_segments: List[Dict[str, Any]] = []
    for seg in raw_iter:
        text = seg.text.strip()
        if not text:
            continue
        raw_segments.append({
            "speaker": "Speaker (unidentified)",
            "start_sec": round(float(seg.start), 2),
            "end_sec": round(float(seg.end), 2),
            "text": text,
        })

    if lang is None:
        raw_segments = _recover_speech_gaps(model, audio_path, raw_segments, playable_dur)

    raw_segments = clamp_segments_to_playable_bounds(raw_segments, playable_dur)

    segments: List[Dict[str, Any]] = []
    for idx, seg in enumerate(raw_segments, start=1):
        segments.append({
            "id": f"{meeting_id}_seg_{idx:03d}",
            "speaker": seg["speaker"],
            "start_sec": seg["start_sec"],
            "end_sec": seg["end_sec"],
            "text": seg["text"],
        })
    return {
        "detected_language": info.language,
        "language_probability": round(float(info.language_probability), 4),
        "duration_sec": playable_dur,
        "segments": segments,
    }
