# Philippine Meeting & Action Assistant

[![CI](https://github.com/srosalia/ph-meeting-action-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/srosalia/ph-meeting-action-assistant/actions/workflows/ci.yml)

Teams preparing meeting minutes need to know what was decided, who has a follow-up, and where to check a disputed detail. Upload a recording to get a timestamped summary, decisions, and proposed actions. A reviewer can play the supporting audio from each item and confirm or dismiss proposed actions. The web app processes recordings on the server where you run it.

## Example from the Philippine Senate

In the July 7 excerpt, the chair gives a speaker **five minutes**. That belongs in the minutes as a speaking limit. In the same clip, the chair describes a filing procedure that would apply if a motion were filed. Recording that discussion as an assignment would give someone a task the chair never issued. The saved extraction has **one decision and zero follow-up actions**.

Upload the [July 7 clip](audio/clip1_senate_20260707_002400_002730.mp3) with an original-recording offset of **1,440 seconds** and click the ruling’s evidence button. The saved transcript illustrates how to find the same passage in the full recording. Fresh transcriptions can place the start slightly earlier or later.

```mermaid
flowchart TD
    A["Decision card: five-minute speaking limit"] --> B["Play the supporting passage"]
    B --> C["Uploaded clip starts playback at 02:56.54"]
    C --> D["Add the clip offset of 24:00"]
    D --> E["Same passage in the original recording: 26:56.54"]
```

[Inspect the extracted decision](eval/extractor_outputs.json) · [Read the timestamped transcript](eval/clip1_transcript.json) · [Open the demo walkthrough](demo_script.md)

The two development clips demonstrate a procedural ruling and when to leave the action list empty. Neither clip contains a genuine follow-up assignment. The walkthrough uses a labeled synthetic fixture to demonstrate that confirmed and dismissed actions retain their status after a refresh.

## Where meeting data goes

Web uploads, retries and reprocessing always run Whisper and the local extractor on the app server.
The recording and SQLite database stay on that server. If you access the app from another
computer, the recording will leave your device. The web worker ignores an inherited
`EXTRACTOR_MODE=openai` and does not receive the OpenAI API key.

Direct Python jobs still support optional OpenAI extraction. Choosing it via `EXTRACTOR_MODE=openai`
or `--extractor-mode openai` sends transcript text, segment IDs and timestamps to OpenAI.
Only use it for material you have permission to share. Use `--extractor-mode local` for local extraction.

## Retrying and reprocessing

**Retry Job** is available after failure. Use **Reprocess recording** on a completed meeting
and confirm the prompt to start another attempt. While it runs, reviewers can still check the
last completed transcript and actions. If the first extraction fails, the transcript may appear
as a preview without any extracted items.

Workers refresh their status every 30 seconds. When you open or refresh the web app,
a queued or processing attempt without an update for five minutes becomes **failed**.
Use **Retry Job** to start again. Recovery preserves prior reviews and never starts a worker
automatically. An older worker that resumes cannot publish over the retry.

SQLite publishes the new transcript, playback metadata and validated extraction together.
A late worker cannot replace a newer result. A review carries forward only for a unique match
on the task, assignee, deadline, quote and cited speech including its speaker and timestamps.
Changed or ambiguous items require a fresh review. Previous confirmed and dismissed items
that no longer match are archived locally with their evidence. To inspect them, run

```bash
python3 worker/api_bridge.py --data-dir ./data history --meeting-id MEETING_ID
```

The archive contains transcript excerpts. Apply the same access and retention rules to it
as to the recording. This change cannot restore decisions lost before the update.

## Stack & Model/Browser Setup

- **Web UI & API:** Next.js 14 (TypeScript, App Router, Node 18+) in `web/`
- **Background Worker & Extractor:** Python 3.11 + local `faster-whisper` (`small`, CPU `int8`, multilingual decoding with non-silent gap recovery) in `worker/`
- **Storage:** Zero-credential local SQLite (`worker/db.py`, based on `supabase/migrations/001_initial_schema.sql` with a SQLite-only review archive) + local filesystem audio storage
- **Browser E2E test:** `selenium` + headless `chromium` + `chromedriver` (`tests/test_browser_e2e.py`)

## Clean-Start Setup

### 1. Python dependencies
```bash
python3 -m pip install -r worker/requirements.txt
```

### 2. Web app dependencies & production build
```bash
cd web
npm ci
npm run build
cd ..
```

### 3. Audio clips
Both tested development clips are bundled in `audio/` (decoded playable duration `210.00s`, container `210.096s`):
- `audio/clip1_senate_20260707_002400_002730.mp3` (July 7, offset `1440s`)
- `audio/clip2_senate_20260715_033200_033530.mp3` (July 15, offset `12720s`)

To re-download and re-trim them directly from Internet Archive (requires `ffmpeg`):
```bash
bash scripts/fetch_and_prepare_clips.sh
```

### 4. Initialize storage, optionally seed demo fixture & start the app
```bash
python3 -c "from pathlib import Path; from worker.db import get_store; get_store(Path('./data'))"

# Optional: seed the explicitly labeled synthetic review-persistence fixture into ./data
python3 scripts/seed_demo_fixture.py --data-dir ./data

# Start production web server (spawns local faster-whisper worker on upload)
cd web
PORT=3000 ./node_modules/.bin/next start -p 3000 -H 127.0.0.1
```
Open `http://127.0.0.1:3000`.

## Running Tests & Evaluation

```bash
# 1. Worker and retry regressions, including concurrent attempts and review history
EXTRACTOR_MODE=local python3 -m unittest tests/test_worker.py tests/test_reprocessing.py -v

# After building web/, check uploads and retries with temporary SQLite and fake SDKs
python3 tests/test_web_processing.py

# 2. Frozen-transcript baseline vs. structured extractor evaluation (strict 210.00s playable bounds)
python3 eval/run_eval.py

# 3. Live Next.js + real faster-whisper HTTP upload-to-review integration test
python3 -m unittest tests/test_integration.py -v

# 4. Live headless-Chromium Selenium browser upload-to-review E2E test
python3 -m unittest tests/test_browser_e2e.py -v
```

## Key Files

- [scripts/seed_demo_fixture.py](scripts/seed_demo_fixture.py) — Seeds `[FIXTURE] Synthetic Review Persistence Test` into `./data` (or `--data-dir`).
- [source_manifest.md](source_manifest.md) — Direct archive URLs, provenance, container (`210.096s`) vs. playable (`210.00s`) durations, `ffmpeg` commands, and SHA-256 digests.
- [demo_script.md](demo_script.md) — Walkthrough using actual UI card text, live evidence buttons, and the fixture seeder command.
- [evaluation_report.md](evaluation_report.md) — Semantic decision matching rules, limits, and per-clip baseline vs. structured extractor tables.
- [CHANGELOG.md](CHANGELOG.md) — Summary of the four fixes in this revision.
- [tests/test_results.txt](tests/test_results.txt) — Captured outputs from clean-extract verification.

## License

MIT License. See [LICENSE](LICENSE).
