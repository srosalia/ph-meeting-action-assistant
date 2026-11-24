# Evaluation Report — Philippine Meeting & Action Assistant

## Methodology & Playable-Bounds Policy

- **Identical Frozen ASR Inputs:** Both the unchanged keyword baseline (`worker/baseline_extractor.py`) and the revised structured extractor (`worker/structured_extractor.py`, `local_structured_discourse_v3`) ran on the frozen Whisper transcripts `eval/clip1_transcript.json` (39 segments) and `eval/clip2_transcript.json` (18 segments) without modifying those frozen files.
- **Playable-Duration Bounding:** Both bundled MP3 files have a container duration of `210.096s` (`ffprobe`) and a decoded playable PCM / browser `<audio>` duration of `210.00s`. During evaluation, `eval/run_eval.py` bounds segments in memory to `[0.0, 210.00]` and strictly validates `0 <= start_sec <= end_sec <= 210.00` plus exact segment-ID/span agreement (`0` errors).
- **Audio-Verified Answer Key:** `eval/dev_answer_key.json` was checked against the archived [July 7](https://archive.org/details/philippine-senate-impeachment-trial-2026-07-07) (offset `1440s`) and [July 15](https://archive.org/details/philippine-senate-impeachment-trial-2026-07-15) (offset `12720s`) Senate proceedings. Synthetic regressions remain strictly in `tests/test_worker.py` and out of these recording scores.

## Deterministic Decision Matching Rule (`eval/run_eval.py`)

A predicted decision earns a true positive (`TP`) only when **both** evidence and statement meaning agree:
1. **Evidence alignment:** Predicted `[start_sec, end_sec]` overlaps gold `[clip_start_sec, clip_end_sec]` within `±2.0s`, and if a quote is supplied its normalized content tokens overlap the gold quote/statement.
2. **Statement-only meaning (copied quote cannot rescue a contradictory or wrong claim):**
   - **Polarity / ruling direction:** `classify_ruling_polarity(pred["statement"])` classifies enforce/impose/uphold/cap/approve vs. abolish/lift/remove/waive/deny/reject/negated-enforce. Opposite polarity or missing direction is rejected (`FP`, leaving gold as `FN`).
   - **Material duration:** Normalizes numeric and word durations (e.g., `five-minute` / `5 minutes` -> `(5, "minute")`). When the gold ruling specifies a duration, the predicted statement must state the exact same duration and no conflicting duration.
   - **Topical alignment:** Normalized content tokens from `pred["statement"]` alone must share at least 2 meaningful tokens with `gold["statement"]`.
3. **Limits:** Rule-based polarity, synonym, and duration matching is 100% deterministic and handles standard English legal/procedural paraphrases, but does not perform full open-domain natural language inference for arbitrary figurative phrasing.

---

## Per-Clip Results (Frozen Transcripts)

### Clip 1 — July 7, 2026 (`00:24:00–00:27:30`, offset `1440s`, playable `210.00s`, 39 segments)
*Gold labels: 1 Decision (`clip1_dec_1`: five-minute speaking-limit ruling), 0 Action Items.*

| Method | Category | Gold | Pred | TP | FP | FN | Precision | Recall |
|---|---|---:|---:|---:|---:|---:|---|---|
| Baseline (`keyword_baseline_v1`) | Decisions | 1 | 3 | 0 | 3 | 1 | `0/3 (0.00)` | `0/1 (0.00)` |
| Baseline (`keyword_baseline_v1`) | Action Items | 0 | 16 | 0 | 16 | 0 | `0/16 (0.00)` | `undefined (0 gold items)` |
| Structured (`local_structured_discourse_v3`) | Decisions | 1 | 1 | 1 | 0 | 0 | `1/1 (1.00)` | `1/1 (1.00)` |
| Structured (`local_structured_discourse_v3`) | Action Items | 0 | 0 | 0 | 0 | 0 | `undefined (0 predictions)` | `undefined (0 gold items)` |

### Clip 2 — July 15, 2026 (`03:32:00–03:35:30`, offset `12720s`, playable `210.00s`, 18 segments)
*Gold labels: 0 Decisions, 0 Action Items.*

| Method | Category | Gold | Pred | TP | FP | FN | Precision | Recall |
|---|---|---:|---:|---:|---:|---:|---|---|
| Baseline (`keyword_baseline_v1`) | Decisions | 0 | 1 | 0 | 1 | 0 | `0/1 (0.00)` | `undefined (0 gold items)` |
| Baseline (`keyword_baseline_v1`) | Action Items | 0 | 4 | 0 | 4 | 0 | `0/4 (0.00)` | `undefined (0 gold items)` |
| Structured (`local_structured_discourse_v3`) | Decisions | 0 | 0 | 0 | 0 | 0 | `undefined (0 predictions)` | `undefined (0 gold items)` |
| Structured (`local_structured_discourse_v3`) | Action Items | 0 | 0 | 0 | 0 | 0 | `undefined (0 predictions)` | `undefined (0 gold items)` |

---

## Changes From Previous Evaluation Outputs

- **Aggregate TP/FP/FN scores are unchanged** (`Clip 1`: Structured `TP=1, FP=0, FN=0` decisions, `0` actions; `Clip 2`: `0` decisions, `0` actions; Baseline unchanged).
- **Clip 1 decision wording improved:** Previously omitted `"five minutes"` (`"Enforce the stated speaking-time limit..."`). Now explicitly retains `"five minutes"` and includes dilatory tactics and equal speaking opportunity only because both are supported in `clip1_seg_032`–`035`: *"Enforce the five minutes speaking limit as a procedural ruling, barring dilatory tactics, and afford the same speaking opportunity to the opposing side when their turn arrives."*
- **Clip 2 acknowledgment summary & playable bound repaired:** Previously used a hardcoded `"chair acknowledged presiding-officer lapses"` template and ended at `210.02s`. Now preserves the actual spoken actor and subject from `clip2_seg_017`–`018` and is strictly bounded to `210.00s` playable duration (`201.98–210.00s`).
