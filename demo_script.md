# Demo Script — Philippine Meeting & Action Assistant

This walkthrough demonstrates the upload-to-review workflow on the two public Philippine Senate Impeachment Trial excerpts and an explicitly labeled synthetic review fixture.

---

## Prerequisites

1. Build and start the local Next.js production server (which spawns the local Python `faster-whisper` worker on upload):
   ```bash
   cd web && npm ci && npm run build && PORT=3000 ./node_modules/.bin/next start -p 3000 -H 127.0.0.1
   ```
2. Open `http://127.0.0.1:3000` in your browser.

---

## Scene 1 — July 7 Excerpt: Five-Minute Procedural Ruling vs. Conditional Precedent

1. **Upload Clip 1:**
   - **Meeting title:** `Senate Impeachment Trial — July 7 (00:24:00–00:27:30)`
   - **Offset (sec):** `1440` (corresponds to `00:24:00` in the [July 7 Internet Archive recording](https://archive.org/details/philippine-senate-impeachment-trial-2026-07-07))
   - **File:** `audio/clip1_senate_20260707_002400_002730.mp3`
   - Click **Upload & Transcribe**.
2. **Non-blocking background processing:**
   - The recording appears in the **Recordings** sidebar and transitions `queued` → `transcribing` → `extracting` → `ready` while the UI stays responsive.
3. **Inspect Summary:**
   - The first summary bullet reads: *"Conditional procedure: the chair noted how an earlier motion was handled and stated the same procedure could apply only once a new motion is formally filed."*
   - Clicking its **Play evidence** button jumps the audio player to the start of that supporting passage (around `00:00:00.0` / Orig `00:24:00.0`).
   - Because filing is conditional, no action item is created under **Proposed Action Items**.
4. **Inspect Explicit Decisions (1):**
   - **Live upload:** Find the decision establishing the **five-minute speaking limit** and click its live **Seek to ... (Orig ...)** evidence button. Extra clauses (such as dilatory tactics or equal speaking opportunity) and exact timestamps can vary slightly with live ASR segmentation.
   - **Frozen-transcript example:** On the frozen transcript, the ruling card reads: *"Enforce the five minutes speaking limit as a procedural ruling, barring dilatory tactics, and afford the same speaking opportunity to the opposing side when their turn arrives."*
   - Clicking the evidence button jumps the `<audio>` player in clip time to the start of the supporting passage (which can include brief spoken lead-in), and the status banner confirms `Seeked to clip <MM:SS.d> (original recording <HH:MM:SS.d>)` using `original_sec = 1440 + clip_sec`.
   - Routine floor recognitions (`is recognized`) and immediate directions (`let him finish`, `finish your reply`) are excluded, and `five minutes` is kept as a speaking duration rather than an action deadline.
5. **Inspect Proposed Action Items (0):**
   - Shows *"No explicit action items extracted from this recording."*

---

## Scene 2 — July 15 Excerpt: Role Explanation & Record Acknowledgment With Zero False Actions

1. **Upload Clip 2:**
   - **Meeting title:** `Senate Impeachment Trial — July 15 (03:32:00–03:35:30)`
   - **Offset (sec):** `12720` (corresponds to `03:32:00` in the [July 15 Internet Archive recording](https://archive.org/details/philippine-senate-impeachment-trial-2026-07-15))
   - **File:** `audio/clip2_senate_20260715_033200_033530.mp3`
   - Click **Upload & Transcribe**.
2. **Inspect Summary:**
   - **Role explanation bullet:** *"Procedural explanation: a speaker distinguished counsel's role of asking questions from witnesses' role of supplying testimony, without issuing a new ruling."* On the frozen transcript this passage starts at `121.68s` (`00:02:01.7` / Orig `03:34:01.7`); fresh ASR boundaries can vary slightly. Click **Play evidence** to jump to the start of the supporting passage.
   - **Record acknowledgment bullet:** Reads *"Acknowledgment: The chair acknowledged the presiding officer's lapses on the record."* (omitting uncertain ASR-transcribed names while preserving the verbatim transcript, segment references, and `210.00s` playable clip bound).
3. **Inspect Explicit Decisions (0) & Proposed Action Items (0):**
   - Both lists remain empty (`0 decisions`, `0 action items`).

---

## Scene 3 — Confirm/Dismiss Persistence Across Refresh (Labeled Synthetic Fixture)

Because both audited Senate excerpts contain **0 explicit follow-up action items**, seed the explicitly labeled synthetic fixture into the running demo's data directory:

```bash
python3 scripts/seed_demo_fixture.py --data-dir ./data
```
*(If you started the server with a custom `LOCAL_DATA_DIR`, pass `--data-dir "$LOCAL_DATA_DIR"`.)*

1. Refresh the browser and select **`[FIXTURE] Synthetic Review Persistence Test`** in the **Recordings** sidebar.
2. Under **Proposed Action Items (2)**, inspect the two concrete assignments (`The Secretariat` and `Operations`).
3. Click **Confirm** on the first action item and **Dismiss** on the second action item. Notice the badges update to **`CONFIRMED`** and **`DISMISSED`**.
4. Refresh the browser (`F5` / `Cmd+R`) and reopen **`[FIXTURE] Synthetic Review Persistence Test`**.
5. Verify that item 1 still displays **`CONFIRMED`** and item 2 still displays **`DISMISSED`** from SQLite storage.
