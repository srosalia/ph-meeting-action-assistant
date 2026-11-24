"""Comprehensive unit, discourse, scorer, playable-bounds, and retry-idempotency regressions.

Clearly separates real-transcript checks from synthetic and mocked tests.
"""
import json
import tempfile
import unittest
from pathlib import Path

from eval.run_eval import score_decisions
from worker.db import LocalSQLiteStore
from worker.pipeline import process_meeting_job
from worker.structured_extractor import extract_structured
from worker.timestamps import (
    clamp_extraction_to_playable_bounds,
    clamp_segments_to_playable_bounds,
    clip_to_original_sec,
    format_hms,
    original_to_clip_sec,
    validate_playable_bounds,
)

ROOT = Path(__file__).resolve().parent.parent


class TestMeetingAssistantWorker(unittest.TestCase):
    # --- 1. Discourse & Extraction Regressions (all exercise extract_structured directly) ---

    def test_question_and_tentative_reply_not_mistaken_for_commitment(self):
        """[SYNTHETIC] Reporter question + tentative reply ('We'll look into it.') -> 0 actions, 0 decisions."""
        segments = [
            {"id": "s1", "speaker": "Speaker (unidentified)", "start_sec": 0.0, "end_sec": 5.0,
             "text": "Will the department submit the report by Friday?"},
            {"id": "s2", "speaker": "Speaker (unidentified)", "start_sec": 5.1, "end_sec": 8.0,
             "text": "We'll look into it."},
        ]
        res = extract_structured(segments, mode="local")
        self.assertEqual(res["action_items"], [])
        self.assertEqual(res["decisions"], [])

    def test_takes_note_preserves_actual_actor_and_subject(self):
        """[SYNTHETIC] 'The committee takes note of the budget forecast.' -> preserves actor & subject, no invented lapses, 0 actions/rulings."""
        segments = [
            {"id": "n1", "speaker": "Speaker (unidentified)", "start_sec": 0.0, "end_sec": 4.5,
             "text": "The committee takes note of the budget forecast."},
        ]
        res = extract_structured(segments, mode="local")
        self.assertEqual(res["decisions"], [])
        self.assertEqual(res["action_items"], [])
        self.assertEqual(len(res["summary_bullets"]), 1)
        summary_txt = res["summary_bullets"][0]["text"].lower()
        self.assertIn("committee", summary_txt)
        self.assertIn("budget forecast", summary_txt)
        self.assertNotIn("lapses", summary_txt)
        self.assertNotIn("presiding officer", summary_txt)
        self.assertEqual(res["summary_bullets"][0]["supporting_segment_ids"], ["n1"])

    def test_adjacent_past_precedent_does_not_suppress_independent_commitment(self):
        """[SYNTHETIC] 'That is what we did last year' followed by 'The Secretariat will send the agenda by Friday' -> 1 action."""
        segments = [
            {"id": "adj1", "speaker": "Speaker (unidentified)", "start_sec": 0.0, "end_sec": 4.0,
             "text": "That is what we did last year."},
            {"id": "adj2", "speaker": "Speaker (unidentified)", "start_sec": 4.2, "end_sec": 9.5,
             "text": "The Secretariat will send the agenda by Friday."},
        ]
        res = extract_structured(segments, mode="local")
        self.assertEqual(len(res["action_items"]), 1)
        act = res["action_items"][0]
        self.assertIn("Secretariat", act["assignee"] or "")
        self.assertEqual(act["deadline"], "by Friday")
        self.assertEqual(act["supporting_segment_ids"], ["adj2"])
        self.assertEqual(act["start_sec"], 4.2)
        self.assertEqual(act["end_sec"], 9.5)

    def test_earlier_motion_conditional_and_separate_actors_excluded(self):
        """[SYNTHETIC / PARAPHRASED] Earlier-motion precedent + conditional filing -> 0 actions, preserves condition in summary."""
        segments = [
            {"id": "c1", "speaker": "Speaker (unidentified)", "start_sec": 0.0, "end_sec": 8.0,
             "text": "That request is premature. We will do what we did on the earlier motion for subpoena."},
            {"id": "c2", "speaker": "Speaker (unidentified)", "start_sec": 8.0, "end_sec": 15.0,
             "text": "We require the parties to submit memoranda and the panel will schedule oral arguments."},
            {"id": "c3", "speaker": "Speaker (unidentified)", "start_sec": 15.0, "end_sec": 22.0,
             "text": "If that is the desire of the member, we will do the same once the motion has been filed by prosecutors."},
        ]
        res = extract_structured(segments, mode="local")
        self.assertEqual(res["action_items"], [])
        self.assertTrue(any("conditional" in b["text"].lower() or "once" in b["text"].lower() for b in res["summary_bullets"]))
        cond_b = [b for b in res["summary_bullets"] if "once" in b["text"].lower()][0]
        self.assertGreaterEqual(len(cond_b["supporting_segment_ids"]), 2)

    def test_conditional_approval_excluded_but_adopted_approval_extracted(self):
        """[SYNTHETIC] 'If the motion is approved, we can proceed.' -> 0 decisions; 'The motion is approved.' -> 1 decision."""
        cond_segments = [
            {"id": "m1", "speaker": "Speaker (unidentified)", "start_sec": 0.0, "end_sec": 4.0,
             "text": "If the motion is approved, we can proceed."},
        ]
        cond_res = extract_structured(cond_segments, mode="local")
        self.assertEqual(cond_res["decisions"], [])
        self.assertEqual(cond_res["action_items"], [])

        pos_segments = [
            {"id": "m2", "speaker": "Speaker (unidentified)", "start_sec": 5.0, "end_sec": 8.0,
             "text": "The motion is approved."},
        ]
        pos_res = extract_structured(pos_segments, mode="local")
        self.assertEqual(len(pos_res["decisions"]), 1)
        self.assertIn("motion is approved", pos_res["decisions"][0]["statement"].lower())
        self.assertEqual(pos_res["decisions"][0]["supporting_segment_ids"], ["m2"])

    def test_floor_management_recognitions_and_immediate_directions_excluded(self):
        """[SYNTHETIC] Recognitions ('is recognized') and immediate directions ('let him finish', 'finish your reply') -> 0 decisions, 0 actions."""
        segments = [
            {"id": "f1", "speaker": "Speaker (unidentified)", "start_sec": 34.0, "end_sec": 37.0,
             "text": "The Honorable Member is recognized. You may proceed, sir."},
            {"id": "f2", "speaker": "Speaker (unidentified)", "start_sec": 64.0, "end_sec": 66.0,
             "text": "Counsel for Respondent is recognized."},
            {"id": "f3", "speaker": "Speaker (unidentified)", "start_sec": 98.8, "end_sec": 100.8,
             "text": "Counsel for Respondent kindly let him finish."},
            {"id": "f4", "speaker": "Speaker (unidentified)", "start_sec": 108.8, "end_sec": 113.8,
             "text": "Counsel kindly finish your reply to the objection."},
        ]
        res = extract_structured(segments, mode="local")
        self.assertEqual(res["decisions"], [])
        self.assertEqual(res["action_items"], [])

    def test_chair_acknowledgment_omits_uncertain_senator_name(self):
        """[SYNTHETIC] Chair acknowledgment of lapses retains acknowledgment, segment IDs, and timestamps while omitting uncertain ASR name."""
        segments = [
            {"id": "a1", "speaker": "Speaker (unidentified)", "start_sec": 201.98, "end_sec": 206.38,
             "text": "Chair in humility accepts the Presiding Officer's lapses"},
            {"id": "a2", "speaker": "Speaker (unidentified)", "start_sec": 206.38, "end_sec": 210.0,
             "text": "in this regard as twice pointed out by Senator Judge Piaketa."},
        ]
        res = extract_structured(segments, mode="local")
        self.assertEqual(res["decisions"], [])
        self.assertEqual(res["action_items"], [])
        self.assertEqual(len(res["summary_bullets"]), 1)
        bullet = res["summary_bullets"][0]
        self.assertEqual(
            bullet["text"],
            "Acknowledgment: The chair acknowledged the presiding officer's lapses on the record.",
        )
        self.assertNotIn("piaketa", bullet["text"].lower())
        self.assertEqual(bullet["supporting_segment_ids"], ["a1", "a2"])
        self.assertEqual(bullet["start_sec"], 201.98)
        self.assertEqual(bullet["end_sec"], 210.0)

    def test_request_for_time_versus_procedural_ruling_and_paraphrase(self):
        """[SYNTHETIC / PARAPHRASED] Five-minute ruling retains 'five minutes'; different-duration paraphrase omits unsupported tactics/equal-time."""
        segments = [
            {"id": "r1", "speaker": "Speaker (unidentified)", "start_sec": 158.0, "end_sec": 168.0,
             "text": "Hayaan nyo po kaming magbigyan ng 5 minuto para mailatag namin ang aming punto."},
            {"id": "r2", "speaker": "Speaker (unidentified)", "start_sec": 176.0, "end_sec": 182.0,
             "text": "Although we interpret the rules liberally, neither will we allow dilatory tactics."},
            {"id": "r3", "speaker": "Speaker (unidentified)", "start_sec": 182.0, "end_sec": 188.0,
             "text": "I will bind and hold you to your five minutes."},
            {"id": "r4", "speaker": "Speaker (unidentified)", "start_sec": 189.0, "end_sec": 196.0,
             "text": "We will afford the same opportunity to the counsel for respondents when their turn arrives."},
        ]
        res = extract_structured(segments, mode="local")
        self.assertEqual(res["action_items"], [])
        self.assertEqual(len(res["decisions"]), 1)
        dec = res["decisions"][0]
        self.assertNotIn("r1", dec["supporting_segment_ids"])
        self.assertIn("r3", dec["supporting_segment_ids"])
        self.assertIn("five minutes", dec["statement"].lower())
        self.assertIn("dilatory", dec["statement"].lower())
        self.assertIn("same speaking opportunity", dec["statement"].lower())

        # Paraphrase with different duration (ten minutes) and NO mention of dilatory tactics or equal opportunity
        para_segments = [
            {"id": "p1", "speaker": "Speaker (unidentified)", "start_sec": 10.0, "end_sec": 16.0,
             "text": "The chair limits each speaker to ten minutes."},
        ]
        para_res = extract_structured(para_segments, mode="local")
        self.assertEqual(para_res["action_items"], [])
        self.assertEqual(len(para_res["decisions"]), 1)
        p_stmt = para_res["decisions"][0]["statement"].lower()
        self.assertIn("ten minutes", p_stmt)
        self.assertNotIn("dilatory", p_stmt)
        self.assertNotIn("equal", p_stmt)
        self.assertNotIn("same speaking opportunity", p_stmt)

    def test_genuine_future_assignment_and_paraphrase_synthetic(self):
        """[SYNTHETIC] Genuine unconditional future assignments MUST be extracted (prevents suppressing everything)."""
        segments = [
            {"id": "g1", "speaker": "Speaker (unidentified)", "start_sec": 10.0, "end_sec": 18.0,
             "text": "The Procurement Division will submit the revised procurement schedule by Friday."},
            {"id": "g2", "speaker": "Speaker (unidentified)", "start_sec": 20.0, "end_sec": 27.0,
             "text": "Director Santos agreed to circulate the updated inspection checklist next week."},
            {"id": "g3", "speaker": "Speaker (unidentified)", "start_sec": 30.0, "end_sec": 36.0,
             "text": "We will prepare the written summary."},
        ]
        res = extract_structured(segments, mode="local")
        self.assertEqual(len(res["action_items"]), 3)
        self.assertEqual(res["action_items"][0]["assignee"], "The Procurement Division")
        self.assertEqual(res["action_items"][0]["deadline"], "by Friday")
        self.assertEqual(res["action_items"][1]["assignee"], "Director Santos")
        self.assertEqual(res["action_items"][1]["deadline"], "next week")
        self.assertIsNone(res["action_items"][2]["assignee"])
        self.assertIsNone(res["action_items"][2]["deadline"])

    # --- 2. Semantic Decision Scorer Regressions ---

    def _load_july7_gold_and_genuine_pred(self):
        key = json.loads((ROOT / "eval/dev_answer_key.json").read_text(encoding="utf-8"))
        gold = [c for c in key["clips"] if c["clip_id"] == "clip1"][0]["decisions"]
        tr = json.loads((ROOT / "eval/clip1_transcript.json").read_text(encoding="utf-8"))
        bounded = clamp_segments_to_playable_bounds(tr["segments"], round(float(tr["duration_sec"]), 2))
        pred = extract_structured(bounded, mode="local")["decisions"][0]
        return gold, pred, {s["id"]: s for s in bounded}

    def test_decision_scorer_semantic_and_evidence_cases(self):
        """[SYNTHETIC] Scorer rewards faithful paraphrase and rejects contradiction, wrong duration, and unrelated evidence."""
        gold, genuine_pred, _ = self._load_july7_gold_and_genuine_pred()
        genuine_quote = genuine_pred["quote"]

        # Positive control: genuine ruling with full supporting passage (includes lead-in + ruling) -> TP=1, FP=0, FN=0
        r_pos = score_decisions([genuine_pred], gold)
        self.assertEqual((r_pos["TP"], r_pos["FP"], r_pos["FN"]), (1, 0, 0))

        # Case 1: Faithful paraphrase -> TP=1, FP=0, FN=0
        paraphrase = [
            {
                "statement": "The presiding officer imposes a 5-minute cap on speaking time.",
                "quote": genuine_quote,
                "supporting_segment_ids": genuine_pred["supporting_segment_ids"],
                "start_sec": genuine_pred["start_sec"],
                "end_sec": genuine_pred["end_sec"],
            }
        ]
        r_para = score_decisions(paraphrase, gold)
        self.assertEqual((r_para["TP"], r_para["FP"], r_para["FN"]), (1, 0, 0))

        # Case 2: Opposite ruling with the SAME genuine quote and times -> TP=0, FP=1, FN=1
        contradiction = [
            {
                "statement": "The chair abolishes the five-minute limit.",
                "quote": genuine_quote,
                "supporting_segment_ids": genuine_pred["supporting_segment_ids"],
                "start_sec": genuine_pred["start_sec"],
                "end_sec": genuine_pred["end_sec"],
            }
        ]
        r_contra = score_decisions(contradiction, gold)
        self.assertEqual((r_contra["TP"], r_contra["FP"], r_contra["FN"]), (0, 1, 1))

        # Case 3: Wrong material duration (ten minutes vs five minutes) -> TP=0, FP=1, FN=1
        wrong_dur = [
            {
                "statement": "The chair enforces a ten-minute speaking limit.",
                "quote": genuine_quote,
                "supporting_segment_ids": genuine_pred["supporting_segment_ids"],
                "start_sec": genuine_pred["start_sec"],
                "end_sec": genuine_pred["end_sec"],
            }
        ]
        r_dur = score_decisions(wrong_dur, gold)
        self.assertEqual((r_dur["TP"], r_dur["FP"], r_dur["FN"]), (0, 1, 1))

        # Case 4: Correct statement attached to unrelated evidence -> TP=0, FP=1, FN=1
        unrelated_ev = [
            {
                "statement": "Presiding Officer enforces the five-minute speaking limit.",
                "quote": "The Honorable Member is recognized to speak on the budget.",
                "supporting_segment_ids": ["clip1_seg_006"],
                "start_sec": 27.2,
                "end_sec": 37.06,
            }
        ]
        r_unrel = score_decisions(unrelated_ev, gold)
        self.assertEqual((r_unrel["TP"], r_unrel["FP"], r_unrel["FN"]), (0, 1, 1))

    def test_decision_scorer_passive_negation_rejected(self):
        """[SYNTHETIC] Passive negation ('was not enforced') with genuine quote/IDs/times -> TP=0, FP=1, FN=1."""
        gold, genuine_pred, _ = self._load_july7_gold_and_genuine_pred()
        # Positive control
        r_pos = score_decisions([genuine_pred], gold)
        self.assertEqual((r_pos["TP"], r_pos["FP"], r_pos["FN"]), (1, 0, 0))

        # Change ONLY the predicted statement to passive negation
        passive_neg = dict(genuine_pred)
        passive_neg["statement"] = "The five-minute speaking limit was not enforced."
        r_neg = score_decisions([passive_neg], gold)
        self.assertEqual((r_neg["TP"], r_neg["FP"], r_neg["FN"]), (0, 1, 1))

    def test_decision_scorer_lead_in_only_evidence_rejected(self):
        """[SYNTHETIC] Lead-in-only citation (exact clip1_seg_032 without the ruling segment) -> TP=0, FP=1, FN=1."""
        gold, genuine_pred, seg_map = self._load_july7_gold_and_genuine_pred()
        # Positive control: full supporting passage including lead-in + ruling
        r_pos = score_decisions([genuine_pred], gold)
        self.assertEqual((r_pos["TP"], r_pos["FP"], r_pos["FN"]), (1, 0, 0))

        # Change ONLY evidence IDs, quote, start, and end to exact clip1_seg_032 from frozen transcript
        lead_in_seg = seg_map["clip1_seg_032"]
        lead_in_only = dict(genuine_pred)
        lead_in_only["supporting_segment_ids"] = [lead_in_seg["id"]]
        lead_in_only["quote"] = lead_in_seg["text"]
        lead_in_only["start_sec"] = lead_in_seg["start_sec"]
        lead_in_only["end_sec"] = lead_in_seg["end_sec"]
        r_lead = score_decisions([lead_in_only], gold)
        self.assertEqual((r_lead["TP"], r_lead["FP"], r_lead["FN"]), (0, 1, 1))

    # --- 3. Playable Bounds, Nonzero Offsets & Real Transcripts ---

    def test_playable_bounds_overrun_and_exact_boundary(self):
        """[SYNTHETIC] Observed 210.02s/210.04s overrun is rejected raw and clamped cleanly; exact 210.00s boundary is valid."""
        playable_dur = 210.0
        raw_overrun_segs = [
            {"id": "s1", "speaker": "Speaker (unidentified)", "start_sec": 201.98, "end_sec": 206.38,
             "text": "Chair in humility accepts the Presiding Officer's lapses"},
            {"id": "s2", "speaker": "Speaker (unidentified)", "start_sec": 206.38, "end_sec": 210.04,
             "text": "in this regard as twice pointed out by the Senator Judge."},
        ]
        raw_res = extract_structured(raw_overrun_segs, mode="local")
        raw_errs = validate_playable_bounds(raw_res, raw_overrun_segs, playable_dur)
        self.assertTrue(any("out-of-bounds" in e for e in raw_errs))

        bounded_segs = clamp_segments_to_playable_bounds(raw_overrun_segs, playable_dur)
        bounded_res = clamp_extraction_to_playable_bounds(raw_res, bounded_segs, playable_dur)
        self.assertEqual(bounded_segs[-1]["end_sec"], 210.0)
        self.assertEqual(bounded_res["summary_bullets"][0]["end_sec"], 210.0)
        self.assertEqual(validate_playable_bounds(bounded_res, bounded_segs, playable_dur), [])

        exact_segs = [
            {"id": "e1", "speaker": "Speaker (unidentified)", "start_sec": 205.0, "end_sec": 210.0,
             "text": "The committee takes note of the budget forecast."},
        ]
        exact_res = extract_structured(exact_segs, mode="local")
        self.assertEqual(validate_playable_bounds(exact_res, exact_segs, playable_dur), [])

    def test_nonzero_offsets_and_clip_bounds(self):
        self.assertEqual(original_to_clip_sec(1622.30, clip_offset_sec=1440.0, clip_duration_sec=210.0), 182.30)
        self.assertEqual(clip_to_original_sec(182.30, clip_offset_sec=1440.0), 1622.30)
        self.assertEqual(format_hms(1622.30), "00:27:02.30")

        self.assertEqual(original_to_clip_sec(12921.98, clip_offset_sec=12720.0, clip_duration_sec=210.0), 201.98)
        self.assertEqual(clip_to_original_sec(201.98, clip_offset_sec=12720.0), 12921.98)
        self.assertEqual(format_hms(12921.98), "03:35:21.98")

        self.assertEqual(original_to_clip_sec(12930.0, clip_offset_sec=12720.0, clip_duration_sec=210.0), 210.0)
        with self.assertRaises(ValueError):
            original_to_clip_sec(1400.0, clip_offset_sec=1440.0, clip_duration_sec=210.0)
        with self.assertRaises(ValueError):
            original_to_clip_sec(12930.02, clip_offset_sec=12720.0, clip_duration_sec=210.0)

    def test_real_transcripts_segment_resolution_and_playable_bounds(self):
        """[REAL FROZEN TRANSCRIPTS] Bounded extraction satisfies strict [0, 210.00] playable bounds and exact clip counts."""
        for cid in ("clip1", "clip2"):
            tr = json.loads((ROOT / f"eval/{cid}_transcript.json").read_text(encoding="utf-8"))
            dur = round(float(tr["duration_sec"]), 2)
            bounded_segs = clamp_segments_to_playable_bounds(tr["segments"], dur)
            res = clamp_extraction_to_playable_bounds(extract_structured(bounded_segs, mode="local"), bounded_segs, dur)
            self.assertEqual(validate_playable_bounds(res, bounded_segs, dur), [])
            if cid == "clip1":
                self.assertEqual(len(res["decisions"]), 1)
                self.assertEqual(len(res["action_items"]), 0)
                self.assertIn("five minutes", res["decisions"][0]["statement"].lower())
                self.assertGreaterEqual(len(res["decisions"][0]["supporting_segment_ids"]), 2)
            else:
                self.assertEqual(len(res["decisions"]), 0)
                self.assertEqual(len(res["action_items"]), 0)
                self.assertGreaterEqual(len(res["summary_bullets"]), 2)
                self.assertTrue(
                    any(
                        b["text"] == "Acknowledgment: The chair acknowledged the presiding officer's lapses on the record."
                        for b in res["summary_bullets"]
                    )
                )
                self.assertFalse(any("piaketa" in b["text"].lower() for b in res["summary_bullets"]))

    # --- 4. Retry Idempotency (Explicitly Mocked Failure) ---

    def test_failed_job_retry_without_duplicate_records_mocked(self):
        """[MOCKED transcription/extraction failure] Retry after failure produces zero duplicate segments, decisions, or actions."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            dummy_audio = tmp / "sample.mp3"
            dummy_audio.write_bytes(b"ID3dummy")
            store = LocalSQLiteStore(tmp / "test.db")
            mid = store.create_meeting(
                title="Retry Test Meeting",
                audio_filename="sample.mp3",
                storage_path=str(dummy_audio),
                audio_sha256="a" * 64,
                original_offset_sec=1440.0,
            )
            fake_segments = [
                {"id": f"{mid}_seg_001", "speaker": "Speaker (unidentified)", "start_sec": 10.0, "end_sec": 16.0,
                 "text": "The Procurement Division will submit the report by Friday."},
                {"id": f"{mid}_seg_002", "speaker": "Speaker (unidentified)", "start_sec": 20.0, "end_sec": 26.0,
                 "text": "I will bind and hold you to your five minutes."},
            ]

            def fake_transcribe(audio_path, meeting_id, model_size=None):
                return {"detected_language": "en", "duration_sec": 30.0, "segments": fake_segments}

            def failing_extract(segments, mode=None):
                raise RuntimeError("Simulated transient extractor outage")

            with self.assertRaises(RuntimeError):
                process_meeting_job(mid, store, transcribe_fn=fake_transcribe, extract_fn=failing_extract)

            failed = store.get_meeting_bundle(mid)
            self.assertEqual(failed["meeting"]["status"], "failed")
            self.assertEqual(failed["meeting"]["attempt_count"], 1)
            self.assertEqual(len(failed["segments"]), 2)

            ready1 = process_meeting_job(mid, store, transcribe_fn=fake_transcribe, extract_fn=extract_structured)
            self.assertEqual(ready1["meeting"]["status"], "ready")
            self.assertEqual(ready1["meeting"]["attempt_count"], 2)
            self.assertEqual(len(ready1["segments"]), 2)
            self.assertEqual(len(ready1["decisions"]), 1)
            self.assertEqual(len(ready1["action_items"]), 1)

            ready2 = process_meeting_job(mid, store, transcribe_fn=fake_transcribe, extract_fn=extract_structured)
            self.assertEqual(len(ready2["segments"]), 2)
            self.assertEqual(len(ready2["decisions"]), 1)
            self.assertEqual(len(ready2["action_items"]), 1)


if __name__ == "__main__":
    unittest.main()
