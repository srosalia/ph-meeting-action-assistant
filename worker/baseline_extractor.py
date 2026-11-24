"""Simple keyword/phrase baseline extractor for comparison against the structured extractor.

Intentionally naive: matches surface action/decision keywords without filtering interrogatives,
conditionals, or general procedural commentary.
"""
import re
from typing import Any, Dict, List

ACTION_KEYWORDS = re.compile(
    r"\b(submit|schedule|scheduling|will|require|need to|must|finish|let him|call me out|read into|present|limang minuto)\b",
    re.IGNORECASE,
)
DECISION_KEYWORDS = re.compile(
    r"\b(recognized|accepts|declared|ordered|approved|resolved|ruling)\b",
    re.IGNORECASE,
)
DEADLINE_KEYWORDS = re.compile(
    r"\b(monday|tuesday|wednesday|thursday|friday|tomorrow|next week|today|limang minuto|five minutes|yesterday)\b",
    re.IGNORECASE,
)


def extract_baseline(segments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Run a naive keyword/phrase baseline over Whisper transcript segments."""
    summary_bullets: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    action_items: List[Dict[str, Any]] = []

    for seg in segments[:3]:
        summary_bullets.append({
            "text": seg["text"][:160],
            "supporting_segment_ids": [seg["id"]],
            "start_sec": seg["start_sec"],
            "end_sec": seg["end_sec"],
        })

    for seg in segments:
        txt = seg["text"].strip()
        if not txt:
            continue
        if DECISION_KEYWORDS.search(txt):
            decisions.append({
                "statement": txt[:180],
                "quote": txt,
                "supporting_segment_ids": [seg["id"]],
                "start_sec": seg["start_sec"],
                "end_sec": seg["end_sec"],
            })
        if ACTION_KEYWORDS.search(txt):
            dm = DEADLINE_KEYWORDS.search(txt)
            action_items.append({
                "task": txt[:180],
                "assignee": None,
                "deadline": dm.group(0) if dm else None,
                "quote": txt,
                "supporting_segment_ids": [seg["id"]],
                "start_sec": seg["start_sec"],
                "end_sec": seg["end_sec"],
            })

    return {
        "extractor": "keyword_phrase_baseline_v1",
        "summary_bullets": summary_bullets,
        "decisions": decisions,
        "action_items": action_items,
    }
