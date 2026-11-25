# Philippine Meeting & Action Assistant (`ph-meeting-action-assistant`)

A local-first voice meeting assistant for public Philippine government recordings. Upload an audio clip, run asynchronous local multilingual transcription (`faster-whisper`), inspect grounded summaries, procedural decisions, and proposed action items, click any evidence button to seek the audio player to the start of the supporting passage, and persist Confirm/Dismiss review decisions across page reloads.

## Try the July 7 example

Upload the [July 7 clip](audio/clip1_senate_20260707_002400_002730.mp3) with an original-recording offset of 1,440 seconds. Open the five-minute speaking-limit decision and click its evidence button to hear the supporting passage. The [demo walkthrough](demo_script.md) also shows how to confirm and dismiss actions with the labeled review fixture.

## Stack & Model/Browser Setup

- **Web UI & API:** Next.js 14 (TypeScript, App Router, Node 18+) in `web/`
- **Background Worker & Extractor:** Python 3.11 + local `faster-whisper` (`small`, CPU `int8`, multilingual decoding with non-silent gap recovery) in `worker/`
- **Storage:** Zero-credential local SQLite (`worker/db.py`, mirroring `supabase/migrations/001_initial_schema.sql`) + local filesystem audio storage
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
# 1. Worker, discourse, semantic decision scorer & playable-bounds regressions (14 tests)
python3 -m unittest tests/test_worker.py -v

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
