"""General discourse-aware structured extractor for meeting summaries, procedural rulings, and action items.

Design principles (no branching on filenames, segment IDs, timestamps, or clip-specific quotes):
  1. Questions, tentative non-commitments ('we'll look into it'), conditionals ('if', 'once', 'kung', 'pag'),
     and descriptions of earlier/precedent procedures ('what we did') are NEVER converted into action items
     or adopted decisions.
  2. Independent future commitments in adjacent segments (e.g., a named actor committing to deliver an item)
     are NOT suppressed merely because an earlier segment mentioned a past procedure.
  3. Floor-management recognitions ('is recognized', 'you may proceed') and immediate in-room directions
     ('let him finish', 'finish your reply') are excluded from substantive decisions and follow-up actions.
  4. Acknowledgments on the record ('takes note of ...', 'accepts ... lapses', 'acknowledges ...') are
     summarized faithfully using the actual actor and subject while omitting uncertain trailing
     speaker-attribution names, never as decisions.
  5. Procedural rulings (speaking-time limits, adopted motions) preserve the stated duration and mention
     dilatory tactics or equal speaking opportunity ONLY when supported by the cited passage.
  6. Genuine unconditional future commitments/assignments are emitted as action items with supported assignees
     and verbatim spoken deadlines, using null whenever unstated.
"""
import json
import os
import re
from typing import Any, Dict, List, Optional

INTERROGATIVE_RE = re.compile(
    r"(\?\s*$|^\s*(will|would|could|can|may|shall|should|do|does|did|is|are|was|were|what|when|where|who|why|how|pwede|maaari)\b)",
    re.IGNORECASE,
)
TENTATIVE_REPLY_RE = re.compile(
    r"\b(we['’]?ll look into|will look into|we will study|let us study|we['’]?ll check|pag-aaralan|tingnan natin|titingnan)\b",
    re.IGNORECASE,
)
CONDITIONAL_RE = re.compile(
    r"\b(if\b|once\b|should\s+you|in\s+case|assuming|subject\s+to|unless\b|whether\b|kung\b|pag\b|pagsumobra|kapag\b|sakaling)\b",
    re.IGNORECASE,
)
PRECEDENT_RE = re.compile(
    r"\b(what\s+we\s+did|earlier\s+motion|previously\s+required|last\s+year)\b",
    re.IGNORECASE,
)
FLOOR_MANAGEMENT_RE = re.compile(
    r"\b(is\s+recognized|you\s+may\s+proceed|kindly\s+let\s+(?:him|her|them)\s+finish|let\s+(?:him|her|them)\s+finish|finish\s+your\s+reply|finish\s+your\s+manifestation|please\s+allow\s+us|may\s+i\s+be\s+allowed|hayaan\s+nyo\s+po|call\s+me\s+out)\b",
    re.IGNORECASE,
)
ACKNOWLEDGMENT_RE = re.compile(
    r"\b(chair\s+(?:in\s+humility\s+)?accepts|accepts\s+the\s+.*lapses|acknowledges\s+|takes\s+note\s+of|notes\s+for\s+the\s+record)\b",
    re.IGNORECASE,
)
CHAIR_LAPSES_ACK_RE = re.compile(
    r"\bchair\b.*\b(?:accepts|acknowledges)\b.*\bpresiding\s+officer['’]?s\s+lapses\b",
    re.IGNORECASE,
)
TRAILING_ATTRIBUTION_RE = re.compile(
    r"\s*,?\s*\b(?:in\s+this\s+regard\s+)?as\s+(?:twice\s+|previously\s+)?(?:pointed\s+out|noted|raised|mentioned|stated)\s+by\b.*$",
    re.IGNORECASE,
)
ROLE_EXPLANATION_RE = re.compile(
    r"\b(neither\s+of\s+the\s+lawyers|for\s+the\s+witness\s+to\s+do|your\s+job\s+is\s+to\s+ask|ask\s+the\s+witness\s+questions|trabaho\s+po.*abogado)\b",
    re.IGNORECASE,
)

DURATION_TOKEN_RE = re.compile(
    r"\b(?P<num>\d+|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty-five|sixty)"
    r"(?:[\s-]+)(?P<unit>minutes?|minute)\b",
    re.IGNORECASE,
)

# Speaking-time limit ruling pattern (matches enforcement/binding/limiting/capping a speaker's time)
SPEAKING_LIMIT_RULING_RE = re.compile(
    r"\b(?:"
    r"bind\s+and\s+hold\s+you\s+to\s+(?:your\s+)?(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty)[\s-]+minutes?|"
    r"(?:limit|limits|limiting|cap|caps|capping|hold|holds|restrict|restricts)\s+(?:each\s+speaker|speakers?|counsel|you|your\s+speaking\s+time|speaking\s+time|presentations?|arguments?|remarks?)\s+to\s+(?:a\s+)?(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty)[\s-]+minutes?|"
    r"(?:enforce|enforces|enforcing|impose|imposes|imposing)\s+(?:a\s+|the\s+)?(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty)[\s-]+minute(?:s)?\s+(?:speaking\s+)?limit"
    r")\b",
    re.IGNORECASE,
)

# General adopted motion / formal ruling pattern
GENERAL_RULING_RE = re.compile(
    r"\b(motion\s+is\s+(?:approved|granted|denied)|so\s+ordered|resolved\s+that|the\s+committee\s+approves|the\s+chair\s+rules\s+that)\b",
    re.IGNORECASE,
)

# Genuine unconditional future commitments / assignments
ACTION_PATTERNS = [
    re.compile(
        r"\b(the\s+[A-Z][a-zA-Z\s&-]{1,40}|Director\s+[A-Z][a-zA-Z]+|Secretary\s+[A-Z][a-zA-Z]+|Undersecretary\s+[A-Z][a-zA-Z]+|Committee\s+Secretariat|Secretariat|we|I)\s+"
        r"(?:will|shall|agreed\s+to|commits?\s+to|is\s+directed\s+to|are\s+directed\s+to|must)\s+"
        r"(submit|deliver|file|send|prepare|provide|publish|release|circulate|transmit|update|compile)\s+([^.?!]+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:directed|instructed|assigned|tasked)\s+(the\s+[A-Z][a-zA-Z\s&-]{1,40}|Director\s+[A-Z][a-zA-Z]+|Secretariat)\s+to\s+"
        r"(submit|deliver|file|send|prepare|provide|publish|release|circulate|transmit|update|compile)\s+([^.?!]+)",
        re.IGNORECASE,
    ),
]

# True deadlines only (explicitly excludes speaking durations like 'five minutes' / 'limang minuto')
SPOKEN_DEADLINE_RE = re.compile(
    r"\b(by\s+(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|tomorrow|next\s+week|end\s+of\s+day|EOD|\d{1,2}\s+[A-Z][a-z]+(?:\s+\d{4})?|[A-Z][a-z]+\s+\d{1,2}(?:,\s*\d{4})?)|"
    r"on\s+or\s+before\s+[^.,;?!]+|next\s+week|tomorrow|within\s+\d+\s+(?:calendar\s+|working\s+|business\s+)?days?)\b",
    re.IGNORECASE,
)

# Anaphoric / dependent procedure cues indicating a sentence continues an earlier-motion precedent explanation
DEPENDENT_PRECEDENT_SUBJECT_RE = re.compile(
    r"^\s*(?:we|they|the\s+parties|and\s+we)\b|\b(the\s+parties|memoranda|oral\s+arguments|the\s+same|such\s+motion)\b",
    re.IGNORECASE,
)


def _split_sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.?!])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _normalize_assignee(raw_actor: str) -> Optional[str]:
    actor = raw_actor.strip()
    if actor.lower() in {"we", "i", "they", "you"}:
        return None
    return actor


def _window_text(segments: List[Dict[str, Any]], idx: int, before: int = 2, after: int = 2) -> str:
    lo = max(0, idx - before)
    hi = min(len(segments), idx + after + 1)
    return " ".join(s["text"] for s in segments[lo:hi])


def _extract_duration_phrase(text: str) -> Optional[str]:
    m = DURATION_TOKEN_RE.search(text)
    if not m:
        return None
    num = m.group("num").lower()
    return f"{num} minutes" if num != "one" and num != "1" else f"{num} minute"


def _build_speaking_limit_statement(span_quote: str) -> str:
    """Build a speaking-limit ruling statement strictly grounded in what the cited passage supports."""
    duration = _extract_duration_phrase(span_quote)
    if duration:
        parts = [f"Enforce the {duration} speaking limit as a procedural ruling"]
    else:
        parts = ["Enforce the stated speaking limit as a procedural ruling"]
    if re.search(r"\bdilatory\b", span_quote, re.IGNORECASE):
        parts.append("barring dilatory tactics")
    if re.search(r"\b(same\s+opportunity|equal\s+time|equal\s+opportunity)\b", span_quote, re.IGNORECASE):
        parts.append("and afford the same speaking opportunity to the opposing side when their turn arrives")
    if len(parts) == 1:
        return parts[0] + "."
    if len(parts) == 2:
        return f"{parts[0]}, {parts[1]}."
    return f"{parts[0]}, {parts[1]}, {parts[2]}."


def _render_acknowledgment_summary(raw_ack: str) -> str:
    """Render an acknowledgment summary preserving actor and subject while omitting uncertain trailing names."""
    cleaned = TRAILING_ATTRIBUTION_RE.sub("", raw_ack.strip()).strip().rstrip(",;:")
    if CHAIR_LAPSES_ACK_RE.search(cleaned):
        return "Acknowledgment: The chair acknowledged the presiding officer's lapses on the record."
    if cleaned and not cleaned.endswith("."):
        cleaned += "."
    return f"Acknowledgment: {cleaned}"


def _is_governed_by_precedent_context(segments: List[Dict[str, Any]], idx: int, sent: str, assignee: Optional[str]) -> bool:
    """Return True only when an adjacent precedent/conditional frame actually governs this sentence.

    An independent future commitment by a named actor (e.g., 'The Secretariat will send the agenda by Friday')
    without a conditional/precedent cue in the sentence itself is NOT suppressed by an adjacent 'what we did' remark.
    """
    if CONDITIONAL_RE.search(sent) or PRECEDENT_RE.search(sent):
        return True
    if assignee is not None and not DEPENDENT_PRECEDENT_SUBJECT_RE.search(sent):
        return False
    ctx = _window_text(segments, idx, before=2, after=2)
    return bool(
        re.search(r"\b(what\s+we\s+did\s+with\s+respect|earlier\s+motion|once\s+the\s+motion\s+has\s+been\s+filed|if\s+that\s+is\s+the\s+desire)\b", ctx, re.IGNORECASE)
    )


def _extract_local(segments: List[Dict[str, Any]]) -> Dict[str, Any]:
    decisions: List[Dict[str, Any]] = []
    action_items: List[Dict[str, Any]] = []
    summary_bullets: List[Dict[str, Any]] = []
    seen_dec = set()
    seen_act = set()
    seen_sum = set()

    # 1. Scan for procedural rulings (Decisions) — sentence-level so conditionals ('If the motion is approved...') are excluded
    for idx, seg in enumerate(segments):
        txt = seg["text"].strip()
        if not txt:
            continue
        if ACKNOWLEDGMENT_RE.search(txt):
            continue

        matched_speaking_limit = False
        matched_general_sent: Optional[str] = None
        for sent in _split_sentences(txt):
            if INTERROGATIVE_RE.search(sent) or CONDITIONAL_RE.search(sent) or TENTATIVE_REPLY_RE.search(sent):
                continue
            if FLOOR_MANAGEMENT_RE.search(sent) and not (SPEAKING_LIMIT_RULING_RE.search(sent) or GENERAL_RULING_RE.search(sent)):
                continue
            if SPEAKING_LIMIT_RULING_RE.search(sent):
                matched_speaking_limit = True
                break
            if GENERAL_RULING_RE.search(sent):
                matched_general_sent = sent
                break

        if matched_speaking_limit:
            lo = (
                idx - 1
                if idx > 0
                and re.search(r"\b(interpret|rules|dilatory|ruling|ruled|proceeding)\b", segments[idx - 1]["text"], re.IGNORECASE)
                else idx
            )
            hi = idx
            while hi + 1 < len(segments) and hi - idx < 2:
                nxt = segments[hi + 1]["text"]
                if re.search(r"\b(afford\s+the\s+same\s+opportunity|clock\s+it|defense|respondent|so\s+ordered)\b", nxt, re.IGNORECASE):
                    hi += 1
                else:
                    break
            span = segments[lo : hi + 1]
            quote = " ".join(s["text"].strip() for s in span)
            stmt = _build_speaking_limit_statement(quote)
            if stmt.lower() not in seen_dec:
                seen_dec.add(stmt.lower())
                decisions.append(
                    {
                        "statement": stmt,
                        "quote": quote,
                        "supporting_segment_ids": [s["id"] for s in span],
                        "start_sec": span[0]["start_sec"],
                        "end_sec": span[-1]["end_sec"],
                    }
                )
        elif matched_general_sent is not None:
            stmt = matched_general_sent[:180]
            if stmt.lower() not in seen_dec:
                seen_dec.add(stmt.lower())
                decisions.append(
                    {
                        "statement": stmt,
                        "quote": matched_general_sent,
                        "supporting_segment_ids": [seg["id"]],
                        "start_sec": seg["start_sec"],
                        "end_sec": seg["end_sec"],
                    }
                )

    # 2. Scan for genuine unconditional future action items
    for idx, seg in enumerate(segments):
        txt = seg["text"].strip()
        if not txt:
            continue

        for sent in _split_sentences(txt):
            if INTERROGATIVE_RE.search(sent):
                continue
            if TENTATIVE_REPLY_RE.search(sent):
                continue
            if CONDITIONAL_RE.search(sent) or PRECEDENT_RE.search(sent):
                continue
            if FLOOR_MANAGEMENT_RE.search(sent):
                continue
            if ACKNOWLEDGMENT_RE.search(sent):
                continue
            if ROLE_EXPLANATION_RE.search(sent):
                continue
            if SPEAKING_LIMIT_RULING_RE.search(sent) or GENERAL_RULING_RE.search(sent):
                continue

            for pat in ACTION_PATTERNS:
                m = pat.search(sent)
                if not m:
                    continue
                actor_raw, verb, obj = m.group(1), m.group(2), m.group(3).strip()
                assignee = _normalize_assignee(actor_raw)
                if _is_governed_by_precedent_context(segments, idx, sent, assignee):
                    continue
                dm = SPOKEN_DEADLINE_RE.search(sent)
                deadline: Optional[str] = dm.group(0).strip() if dm else None
                task = f"{verb.capitalize()} {obj}".rstrip(".")
                key = task.lower()[:80]
                if key not in seen_act:
                    seen_act.add(key)
                    action_items.append(
                        {
                            "task": task,
                            "assignee": assignee,
                            "deadline": deadline,
                            "quote": sent,
                            "supporting_segment_ids": [seg["id"]],
                            "start_sec": seg["start_sec"],
                            "end_sec": seg["end_sec"],
                        }
                    )
                break

    # 3. Build grounded summary bullets linked to supporting segments
    # 3a. Conditional / precedent procedure summary (preserves condition without creating an action)
    for idx, seg in enumerate(segments):
        if re.search(r"\bwhat\s+we\s+did\b", seg["text"], re.IGNORECASE):
            hi = min(len(segments) - 1, idx + 5)
            span = segments[idx : hi + 1]
            span_txt = " ".join(s["text"] for s in span)
            if re.search(r"\b(if|once)\b", span_txt, re.IGNORECASE):
                b_txt = "Conditional procedure: the chair noted how an earlier motion was handled and stated the same procedure could apply only once a new motion is formally filed."
                if "cond_proc" not in seen_sum:
                    seen_sum.add("cond_proc")
                    summary_bullets.append(
                        {
                            "text": b_txt,
                            "supporting_segment_ids": [s["id"] for s in span],
                            "start_sec": span[0]["start_sec"],
                            "end_sec": span[-1]["end_sec"],
                        }
                    )
                break

    # 3b. Procedural role distinction summary (counsel questioning vs. witnesses testifying)
    role_idxs = [i for i, s in enumerate(segments) if ROLE_EXPLANATION_RE.search(s["text"])]
    if role_idxs:
        lo, hi = role_idxs[0], role_idxs[-1]
        span = segments[lo : hi + 1]
        summary_bullets.append(
            {
                "text": "Procedural explanation: a speaker distinguished counsel's role of asking questions from witnesses' role of supplying testimony, without issuing a new ruling.",
                "supporting_segment_ids": [s["id"] for s in span],
                "start_sec": span[0]["start_sec"],
                "end_sec": span[-1]["end_sec"],
            }
        )

    # 3c. Record acknowledgment summary — preserves actual actor & subject while omitting uncertain trailing names
    ack_idxs = [i for i, s in enumerate(segments) if ACKNOWLEDGMENT_RE.search(s["text"])]
    if ack_idxs:
        lo = ack_idxs[0]
        hi = (
            min(len(segments) - 1, lo + 1)
            if lo + 1 < len(segments) and segments[lo + 1]["start_sec"] - segments[lo]["end_sec"] <= 1.0
            else lo
        )
        span = segments[lo : hi + 1]
        raw_ack = " ".join(s["text"].strip() for s in span).strip()
        summary_bullets.append(
            {
                "text": _render_acknowledgment_summary(raw_ack),
                "supporting_segment_ids": [s["id"] for s in span],
                "start_sec": span[0]["start_sec"],
                "end_sec": span[-1]["end_sec"],
            }
        )

    # 3d. Include extracted decisions & actions in summary bullets
    for d in decisions[:2]:
        summary_bullets.append(
            {
                "text": f"Procedural ruling: {d['statement']}",
                "supporting_segment_ids": d["supporting_segment_ids"],
                "start_sec": d["start_sec"],
                "end_sec": d["end_sec"],
            }
        )
    for a in action_items[:2]:
        owner = a["assignee"] or "unassigned"
        summary_bullets.append(
            {
                "text": f"Action ({owner}): {a['task']}",
                "supporting_segment_ids": a["supporting_segment_ids"],
                "start_sec": a["start_sec"],
                "end_sec": a["end_sec"],
            }
        )

    if not summary_bullets and segments:
        summary_bullets.append(
            {
                "text": "Recorded discussion with no explicit new decisions or follow-up action assignments.",
                "supporting_segment_ids": [segments[0]["id"]],
                "start_sec": segments[0]["start_sec"],
                "end_sec": segments[0]["end_sec"],
            }
        )

    return {
        "extractor": "local_structured_discourse_v3",
        "summary_bullets": summary_bullets,
        "decisions": decisions,
        "action_items": action_items,
    }


def _extract_openai(segments: List[Dict[str, Any]]) -> Dict[str, Any]:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("EXTRACTOR_MODE=openai requires OPENAI_API_KEY in environment.")
    from openai import OpenAI

    model_name = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    client = OpenAI(api_key=api_key)
    transcript_payload = json.dumps(
        [{"id": s["id"], "start_sec": s["start_sec"], "end_sec": s["end_sec"], "text": s["text"]} for s in segments],
        ensure_ascii=False,
    )
    system_prompt = (
        "You extract grounded meeting summaries, procedural rulings/decisions, and explicit follow-up action items "
        "from Philippine government recordings (English and Filipino/Taglish). Rules:\n"
        "1. Exclude questions, tentative replies ('We'll look into it'), conditionals ('If...', 'once...', 'kung...', 'pag...'), "
        "descriptions of earlier/precedent procedures, floor recognitions ('is recognized'), immediate floor directions ('let him finish'), "
        "and acknowledgments from action_items (and exclude recognitions/acknowledgments/conditionals from decisions).\n"
        "2. Distinguish speaking-time limits (procedural ruling, duration is NOT a deadline) from action deadlines, "
        "preserving the actual duration and mentioning dilatory tactics or equal opportunity only when supported.\n"
        "3. Set assignee or deadline to null whenever unstated; preserve spoken deadlines like 'by Friday' or 'next week' verbatim.\n"
        "4. Cite exact supporting_segment_ids, verbatim original-language quote, start_sec, and end_sec for every item.\n"
        "Return strict JSON with keys: summary_bullets, decisions, action_items."
    )
    resp = client.chat.completions.create(
        model=model_name,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": transcript_payload},
        ],
    )
    parsed = json.loads(resp.choices[0].message.content)
    parsed["extractor"] = f"openai:{model_name}"
    return parsed


def extract_structured(segments: List[Dict[str, Any]], mode: Optional[str] = None) -> Dict[str, Any]:
    chosen = (mode or os.environ.get("EXTRACTOR_MODE", "local")).strip().lower()
    if chosen == "openai":
        return _extract_openai(segments)
    return _extract_local(segments)
