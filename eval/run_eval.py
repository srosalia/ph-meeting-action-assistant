#!/usr/bin/env python3
"""Evaluate unchanged keyword baseline vs. revised structured extractor on frozen Whisper transcripts.

Reads eval/clip1_transcript.json and eval/clip2_transcript.json (without rewriting them),
bounds transcript segments in memory to each clip's decoded playable duration, scores against
eval/dev_answer_key.json using deterministic semantic + evidence matching for decisions,
enforces strict playable bounds (0 <= start_sec <= end_sec <= playable_duration_sec),
and reports TP/FP/FN and precision/recall (marked undefined when denominator is 0).

Decision matching rule (deterministic):
  1. Evidence span & support:
     - Predicted [start_sec, end_sec] must overlap gold [clip_start_sec, clip_end_sec] (within +/- 2.0s).
     - Cited quote must overlap the gold quote/statement tokens, AND when the gold ruling specifies a
       material duration (e.g. five minutes), the cited quote itself must contain that material duration
       and a limit/ruling support cue (so lead-in-only passages that never state the limit are rejected,
       while full passages that include both lead-in and ruling are accepted).
  2. Statement-only meaning (copied quote cannot rescue a contradictory or wrong statement):
     - Ruling polarity/direction: classifies active and passive enforce/impose/approve/uphold/cap vs.
       abolish/lift/remove/waive/deny/reject/repeal or active/passive negation ('was not enforced',
       'not approved', 'never imposed'). Opposite polarities are rejected (FP/FN).
     - Material duration: normalizes spoken/numeric durations (e.g. 'five-minute' -> (5, 'minute')).
       If the gold ruling states a material duration, the predicted statement must state the same
       duration and no conflicting duration.
     - Topical alignment: normalized content tokens from pred['statement'] alone must share at
       least 2 meaningful tokens with gold['statement'].
  Limits: rule-based polarity/duration matching handles paraphrases with standard English legal/
  procedural verbs and numeric/word durations, but does not perform full open-domain NLI.
"""
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from worker.baseline_extractor import extract_baseline
from worker.structured_extractor import extract_structured
from worker.timestamps import (
    clamp_extraction_to_playable_bounds,
    clamp_segments_to_playable_bounds,
    validate_playable_bounds,
)

STOPWORDS = {
    "the", "a", "an", "to", "of", "for", "on", "in", "and", "is", "are", "by", "this", "that",
    "as", "with", "your", "will", "be", "when", "their", "its", "from", "at", "into", "has",
}

NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "fifteen": "15", "twenty": "20",
    "thirty": "30", "forty": "40", "forty-five": "45", "sixty": "60",
}

SYNONYM_MAP = {
    "minutes": "minute",
    "mins": "minute",
    "min": "minute",
    "hours": "hour",
    "hrs": "hour",
    "days": "day",
    "cap": "limit",
    "caps": "limit",
    "capping": "limit",
    "limits": "limit",
    "limited": "limit",
    "limiting": "limit",
    "enforces": "enforce",
    "enforcing": "enforce",
    "enforced": "enforce",
    "imposes": "enforce",
    "impose": "enforce",
    "imposing": "enforce",
    "imposed": "enforce",
    "upholds": "enforce",
    "uphold": "enforce",
    "upheld": "enforce",
    "holds": "enforce",
    "hold": "enforce",
    "held": "enforce",
    "binds": "enforce",
    "bind": "enforce",
    "bound": "enforce",
    "restricts": "limit",
    "restrict": "limit",
    "restricted": "limit",
    "speaker": "speaking",
    "speakers": "speaking",
    "time": "speaking",
    "chair": "presiding",
    "chairperson": "presiding",
    "ruling": "procedural",
    "rules": "procedural",
}

NEGATIVE_POLARITY_RE = re.compile(
    r"\b("
    r"abolish\w*|lift\w*|remov\w*|waiv\w*|rescind\w*|repeal\w*|cancel\w*|drop\w*|eliminat\w*|"
    r"reject\w*|deni\w*|deny|overturn\w*|suspend\w*|revok\w*|scrap\w*|end\s+the\s+.*limit|"
    r"(?:not|never|no\s+longer|declines?\s+to|refuses?\s+to|fails?\s+to)\s+"
    r"(?:be\s+|been\s+)?(?:enforc\w*|impos\w*|uphold\w*|upheld|bind\w*|bound|hold\w*|held|appl\w*|limit\w*|cap\w*|restrict\w*|approv\w*|grant\w*|adopt\w*)|"
    r"without\s+(?:a\s+|any\s+)?(?:speaking\s+)?limit"
    r")\b",
    re.IGNORECASE,
)

POSITIVE_POLARITY_RE = re.compile(
    r"\b("
    r"enforc\w*|impos\w*|uphold\w*|upheld|bind\w*|bound|hold\w*|held|limit\w*|cap\w*|restrict\w*|"
    r"approv\w*|grant\w*|adopt\w*|retain\w*|maintain\w*|so\s+ordered"
    r")\b",
    re.IGNORECASE,
)

DURATION_RE = re.compile(
    r"\b(?P<num>\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty-five|sixty)"
    r"[\s-]+(?P<unit>minutes?|mins?|hours?|hrs?|days?)\b",
    re.IGNORECASE,
)

EVIDENCE_LIMIT_CUE_RE = re.compile(
    r"\b(bind|hold|limit\w*|cap\w*|restrict\w*|enforc\w*|impos\w*|minute|minutes|time|ruling|ruled|ordered|approv\w*|grant\w*|deni\w*)\b",
    re.IGNORECASE,
)


def content_tokens(text: str) -> Set[str]:
    raw = re.findall(r"[a-z0-9]+", (text or "").lower())
    out: Set[str] = set()
    for t in raw:
        t = NUMBER_WORDS.get(t, t)
        t = SYNONYM_MAP.get(t, t)
        if (len(t) >= 3 or t.isdigit()) and t not in STOPWORDS:
            out.add(t)
    return out


def extract_durations(text: str) -> Set[Tuple[int, str]]:
    found: Set[Tuple[int, str]] = set()
    for m in DURATION_RE.finditer(text or ""):
        raw_num = m.group("num").lower()
        num_str = NUMBER_WORDS.get(raw_num, raw_num)
        unit = SYNONYM_MAP.get(m.group("unit").lower(), m.group("unit").lower())
        try:
            found.add((int(num_str), unit))
        except ValueError:
            continue
    return found


def classify_ruling_polarity(statement: str) -> Optional[str]:
    """Classify ruling direction from the claimed statement alone: 'negative', 'positive', or None."""
    if not statement:
        return None
    if NEGATIVE_POLARITY_RE.search(statement):
        return "negative"
    if POSITIVE_POLARITY_RE.search(statement):
        return "positive"
    return None


def intervals_overlap(a_start: float, a_end: float, b_start: float, b_end: float, tol: float = 2.0) -> bool:
    return (a_start <= b_end + tol) and (b_start <= a_end + tol)


def match_decision(pred: Dict[str, Any], gold: Dict[str, Any]) -> Tuple[bool, str]:
    """Deterministically verify both evidence support (including material limit/duration) and statement meaning."""
    # 1. Evidence interval overlap
    if not intervals_overlap(pred["start_sec"], pred["end_sec"], gold["clip_start_sec"], gold["clip_end_sec"]):
        return False, "evidence_time_mismatch"

    pred_stmt = (pred.get("statement") or "").strip()
    gold_stmt = (gold.get("statement") or "").strip()
    if not pred_stmt:
        return False, "empty_statement"

    gold_durs = extract_durations(gold_stmt)
    pred_quote = (pred.get("quote") or "").strip()
    gold_quote_ref = gold.get("supporting_quote_hint", "") + " " + gold_stmt

    # 2. Cited passage support check (lead-in-only passages that omit the material limit/duration are rejected)
    if pred_quote:
        if not (content_tokens(pred_quote) & content_tokens(gold_quote_ref)):
            return False, "evidence_quote_mismatch"
        if gold_durs:
            quote_durs = extract_durations(pred_quote)
            if not gold_durs.issubset(quote_durs):
                return False, f"evidence_missing_material_duration(quote={sorted(quote_durs)},gold={sorted(gold_durs)})"
            if not EVIDENCE_LIMIT_CUE_RE.search(pred_quote):
                return False, "evidence_missing_limit_support"
    elif gold_durs:
        return False, "missing_evidence_quote"

    # 3. Statement-only meaning (copied quote cannot rescue a contradictory or wrong statement)
    # 3a. Polarity / ruling direction (handles active & passive negation)
    gold_pol = classify_ruling_polarity(gold_stmt)
    pred_pol = classify_ruling_polarity(pred_stmt)
    if gold_pol is not None and pred_pol is not None and pred_pol != gold_pol:
        return False, f"polarity_contradiction(pred={pred_pol},gold={gold_pol})"
    if gold_pol is not None and pred_pol is None:
        return False, "missing_ruling_direction"

    # 3b. Material duration agreement in the claimed statement
    pred_durs = extract_durations(pred_stmt)
    if gold_durs:
        if not pred_durs:
            return False, f"missing_material_duration(gold={sorted(gold_durs)})"
        if pred_durs != gold_durs:
            return False, f"duration_mismatch(pred={sorted(pred_durs)},gold={sorted(gold_durs)})"

    # 3c. Topical token overlap on statement alone
    p_toks = content_tokens(pred_stmt)
    g_toks = content_tokens(gold_stmt)
    shared = p_toks & g_toks
    if len(shared) < 2:
        return False, f"insufficient_statement_overlap(shared={sorted(shared)})"

    return True, "matched"


def score_decisions(preds: List[Dict[str, Any]], golds: List[Dict[str, Any]]) -> Dict[str, Any]:
    matched_gold_ids = set()
    tp = 0
    fp = 0
    details = []

    for p in preds:
        matched_g = None
        reject_reasons: List[str] = []
        for g in golds:
            if g["id"] in matched_gold_ids:
                continue
            ok, reason = match_decision(p, g)
            if ok:
                matched_g = g
                break
            reject_reasons.append(f"{g['id']}:{reason}")
        if matched_g is not None:
            matched_gold_ids.add(matched_g["id"])
            tp += 1
            details.append({
                "status": "TP",
                "matched_gold_id": matched_g["id"],
                "pred_statement": p.get("statement", ""),
                "pred_start_sec": p["start_sec"],
                "pred_end_sec": p["end_sec"],
                "gold_start_sec": matched_g["clip_start_sec"],
                "gold_end_sec": matched_g["clip_end_sec"],
                "start_err_sec": round(abs(p["start_sec"] - matched_g["clip_start_sec"]), 2),
                "supporting_segment_ids": p.get("supporting_segment_ids", []),
            })
        else:
            fp += 1
            details.append({
                "status": "FP",
                "pred_text": p.get("statement", ""),
                "reject_reasons": reject_reasons,
                "pred_start_sec": p["start_sec"],
                "pred_end_sec": p["end_sec"],
                "supporting_segment_ids": p.get("supporting_segment_ids", []),
            })

    missed = [g["id"] for g in golds if g["id"] not in matched_gold_ids]
    fn = len(missed)
    pred_n = len(preds)
    gold_n = len(golds)
    precision = f"{tp}/{pred_n} ({tp/pred_n:.2f})" if pred_n > 0 else "undefined (0 predictions)"
    recall = f"{tp}/{gold_n} ({tp/gold_n:.2f})" if gold_n > 0 else "undefined (0 gold items)"
    return {
        "gold_count": gold_n,
        "predicted_count": pred_n,
        "TP": tp,
        "FP": fp,
        "FN": fn,
        "missed_ids": missed,
        "precision": precision,
        "recall": recall,
        "details": details,
    }


def score_items(preds: List[Dict[str, Any]], golds: List[Dict[str, Any]], pred_text_key: str, gold_text_key: str) -> Dict[str, Any]:
    if pred_text_key == "statement" and gold_text_key == "statement":
        return score_decisions(preds, golds)

    matched_gold_ids = set()
    tp = 0
    fp = 0
    details = []

    for p in preds:
        p_toks = content_tokens(p.get(pred_text_key, ""))
        matched_g = None
        for g in golds:
            if g["id"] in matched_gold_ids:
                continue
            if intervals_overlap(p["start_sec"], p["end_sec"], g["clip_start_sec"], g["clip_end_sec"]):
                g_toks = content_tokens(g.get(gold_text_key, ""))
                if len(p_toks & g_toks) >= 2:
                    matched_g = g
                    break
        if matched_g is not None:
            matched_gold_ids.add(matched_g["id"])
            tp += 1
            details.append({
                "status": "TP",
                "matched_gold_id": matched_g["id"],
                "pred_start_sec": p["start_sec"],
                "pred_end_sec": p["end_sec"],
                "gold_start_sec": matched_g["clip_start_sec"],
                "gold_end_sec": matched_g["clip_end_sec"],
                "start_err_sec": round(abs(p["start_sec"] - matched_g["clip_start_sec"]), 2),
                "supporting_segment_ids": p.get("supporting_segment_ids", []),
            })
        else:
            fp += 1
            details.append({
                "status": "FP",
                "pred_text": p.get(pred_text_key, ""),
                "pred_assignee": p.get("assignee"),
                "pred_deadline": p.get("deadline"),
                "pred_start_sec": p["start_sec"],
                "pred_end_sec": p["end_sec"],
                "supporting_segment_ids": p.get("supporting_segment_ids", []),
            })

    missed = [g["id"] for g in golds if g["id"] not in matched_gold_ids]
    fn = len(missed)
    pred_n = len(preds)
    gold_n = len(golds)
    precision = f"{tp}/{pred_n} ({tp/pred_n:.2f})" if pred_n > 0 else "undefined (0 predictions)"
    recall = f"{tp}/{gold_n} ({tp/gold_n:.2f})" if gold_n > 0 else "undefined (0 gold items)"
    return {
        "gold_count": gold_n,
        "predicted_count": pred_n,
        "TP": tp,
        "FP": fp,
        "FN": fn,
        "missed_ids": missed,
        "precision": precision,
        "recall": recall,
        "details": details,
    }


def main():
    key = json.loads((ROOT / "eval/dev_answer_key.json").read_text(encoding="utf-8"))
    baseline_out = {}
    extractor_out = {}
    eval_summary = {}

    for clip in key["clips"]:
        cid = clip["clip_id"]
        tr = json.loads((ROOT / f"eval/{cid}_transcript.json").read_text(encoding="utf-8"))
        # Apply playable-duration bounding in memory without rewriting frozen transcript files
        playable_dur = round(float(tr["duration_sec"]), 2)
        bounded_segs = clamp_segments_to_playable_bounds(tr["segments"], playable_dur)

        b_res = clamp_extraction_to_playable_bounds(extract_baseline(bounded_segs), bounded_segs, playable_dur)
        e_res = clamp_extraction_to_playable_bounds(extract_structured(bounded_segs, mode="local"), bounded_segs, playable_dur)

        b_errs = validate_playable_bounds(b_res, bounded_segs, playable_dur)
        e_errs = validate_playable_bounds(e_res, bounded_segs, playable_dur)
        assert not b_errs, f"Baseline playable-bound/resolution errors on {cid}: {b_errs}"
        assert not e_errs, f"Extractor playable-bound/resolution errors on {cid}: {e_errs}"

        baseline_out[cid] = b_res
        extractor_out[cid] = e_res

        eval_summary[cid] = {
            "playable_duration_sec": playable_dur,
            "original_offset_sec": tr["original_offset_sec"],
            "segment_count": len(bounded_segs),
            "baseline": {
                "decisions": score_decisions(b_res["decisions"], clip["decisions"]),
                "action_items": score_items(b_res["action_items"], clip["action_items"], "task", "task"),
            },
            "structured_extractor": {
                "decisions": score_decisions(e_res["decisions"], clip["decisions"]),
                "action_items": score_items(e_res["action_items"], clip["action_items"], "task", "task"),
                "summary_bullet_count": len(e_res["summary_bullets"]),
            },
        }

    (ROOT / "eval/baseline_outputs.json").write_text(json.dumps(baseline_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (ROOT / "eval/extractor_outputs.json").write_text(json.dumps(extractor_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (ROOT / "eval/eval_summary.json").write_text(json.dumps(eval_summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(eval_summary, indent=2))


if __name__ == "__main__":
    main()
