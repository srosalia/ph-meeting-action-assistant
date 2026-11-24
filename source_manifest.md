# Source Manifest — Public Philippine Government Recordings

## Provenance & Reuse Notice

- **Original publisher / proceeding:** Senate of the Philippines (Sitting as an Impeachment Court — Impeachment Trial of Vice President Sara Zimmerman Duterte, July 2026), originally broadcast on the official Senate of the Philippines YouTube channel.
- **Archive host:** Internet Archive (`archive.org`), which mirrors the public broadcast audio tracks and accompanying automatic captions.
- **Automatic captions vs. official record:** The `.srt` files hosted alongside the audio on Internet Archive (`en-orig.srt`, `fil-orig.srt`) are YouTube automatic captions, not official verbatim Senate stenographic transcripts. They were used solely as a locator during manual audio review; all extraction and evaluation run on local `faster-whisper` ASR transcripts generated from the audio clips.
- **Reuse status:** Official public proceedings of the Senate of the Philippines are works of the Government of the Philippines under **Republic Act No. 8293 (Intellectual Property Code of the Philippines), Section 176**, which provides that no copyright subsists in any work of the Government of the Philippines. No commercial exploitation is performed; the clips are used strictly for technical evaluation and demonstration.
- **Note on `pco.gov.ph`:** Presidential Communications Office (`pco.gov.ph`) pages were blocked by interactive Cloudflare human verification in this environment, so public-domain Senate of the Philippines proceedings hosted on Internet Archive were selected instead.

---

## Clip 1 — Senate Impeachment Trial (July 7, 2026)

| Field | Value |
|---|---|
| **Archive item URL** | https://archive.org/details/philippine-senate-impeachment-trial-2026-07-07 |
| **Original broadcast URL** | https://www.youtube.com/watch?v=DHXtpcWqORo |
| **Direct audio URL** | https://archive.org/download/philippine-senate-impeachment-trial-2026-07-07/%5BA%5D%20Impeachment%20Trial%20of%20Vice%20President%20Sara%20Zimmerman%20Duterte%20%28July%207%2C%202026%29%20%5BDHXtpcWqORo%5D.webm |
| **Auto-caption locator URL** | https://archive.org/download/philippine-senate-impeachment-trial-2026-07-07/%5BT%5D%20Impeachment%20Trial%20of%20Vice%20President%20Sara%20Zimmerman%20Duterte%20%28July%207%2C%202026%29%20%5BDHXtpcWqORo%5D.en-orig.srt |
| **Original recording interval** | `00:24:00` – `00:27:30` (`1440.0s` – `1650.0s`) |
| **Clip offset (`original_offset_sec`)** | `1440` |
| **Tested local file** | `audio/clip1_senate_20260707_002400_002730.mp3` |
| **Container duration (`ffprobe`)** | `210.096s` (includes MP3 LAME encoder delay/padding frames) |
| **Decoded playable duration (PCM / browser `<audio>`)** | `210.00s` (used as strict upper bound for all exposed timestamps) |
| **Tested file SHA-256** | `d8e50bc95b5c591ee4fcd8f778d32c3d7ad4881a3d86c62e2b7cd8f482a40a31` |
| **Frozen ASR transcript file** | `eval/clip1_transcript.json` (39 segments, `duration_sec=210.0`, detected `tl` prob `0.5192`, Tagalog/English code-switching) |

**Exact `ffmpeg` command used:**
```bash
ffmpeg -y -ss 00:24:00 \
  -i "https://archive.org/download/philippine-senate-impeachment-trial-2026-07-07/%5BA%5D%20Impeachment%20Trial%20of%20Vice%20President%20Sara%20Zimmerman%20Duterte%20%28July%207%2C%202026%29%20%5BDHXtpcWqORo%5D.webm" \
  -t 210 -ac 1 -ar 16000 -b:a 64k \
  audio/clip1_senate_20260707_002400_002730.mp3
```

---

## Clip 2 — Senate Impeachment Trial (July 15, 2026)

| Field | Value |
|---|---|
| **Archive item URL** | https://archive.org/details/philippine-senate-impeachment-trial-2026-07-15 |
| **Original broadcast URL** | https://www.youtube.com/watch?v=S_uQFF-0ciM |
| **Direct audio URL** | https://archive.org/download/philippine-senate-impeachment-trial-2026-07-15/%5BA%5D%20Impeachment%20Trial%20of%20Vice%20President%20Sara%20Zimmerman%20Duterte%20%28July%2015%2C%202026%29%20%5BS_uQFF-0ciM%5D.m4a |
| **Auto-caption locator URL** | https://archive.org/download/philippine-senate-impeachment-trial-2026-07-15/%5BT%5D%20Impeachment%20Trial%20of%20Vice%20President%20Sara%20Zimmerman%20Duterte%20%28July%2015%2C%202026%29%20%5BS_uQFF-0ciM%5D.fil-orig.srt |
| **Original recording interval** | `03:32:00` – `03:35:30` (`12720.0s` – `12930.0s`) |
| **Clip offset (`original_offset_sec`)** | `12720` |
| **Tested local file** | `audio/clip2_senate_20260715_033200_033530.mp3` |
| **Container duration (`ffprobe`)** | `210.096s` (includes MP3 LAME encoder delay/padding frames) |
| **Decoded playable duration (PCM / browser `<audio>`)** | `210.00s` (used as strict upper bound for all exposed timestamps) |
| **Tested file SHA-256** | `374c763eabacb3f991f96ee2b0a982951d8e5f974c793239d936a43739a70cb8` |
| **Frozen ASR transcript file** | `eval/clip2_transcript.json` (18 segments, `duration_sec=210.0`, detected `tl` prob `0.8180`, Tagalog/English code-switching) |

**Exact `ffmpeg` command used:**
```bash
ffmpeg -y -ss 03:32:00 \
  -i "https://archive.org/download/philippine-senate-impeachment-trial-2026-07-15/%5BA%5D%20Impeachment%20Trial%20of%20Vice%20President%20Sara%20Zimmerman%20Duterte%20%28July%2015%2C%202026%29%20%5BS_uQFF-0ciM%5D.m4a" \
  -t 210 -ac 1 -ar 16000 -b:a 64k \
  audio/clip2_senate_20260715_033200_033530.mp3
```

---

## Container vs. Playable Duration & Timestamp Bounds

- **Container vs. decoded playable duration:** `ffprobe -show_entries format=duration` reports `210.096s` for both MP3 clips because MP3 framing includes LAME encoder delay/padding samples. Decoding the audio to PCM (`ffmpeg -i <file> -ac 1 -ar 16000 -f s16le -`) and browser `<audio>.duration` both measure **210.00 seconds** of playable audio.
- **Strict playable bounds:** Both the live worker (`worker/transcriber.py`, `worker/pipeline.py`) and the frozen-transcript evaluator (`eval/run_eval.py`, applied in memory without rewriting frozen JSON files) enforce `0 <= start_sec <= end_sec <= playable_duration_sec` (`210.00s`) and verify that every published evidence span agrees with its bounded supporting segments.
- **Seek behavior & original time:** All stored timestamps are clip-relative (`clip_sec`). The HTML5 `<audio>` player seeks in clip time to the **start of the supporting passage**, which can include brief spoken lead-in. Displayed original-recording timestamps are derived dynamically as `original_sec = clip_offset_sec + clip_sec`.

## Reproducibility & MP3 Hash-Difference Note

- **FFmpeg version tested:** `ffmpeg 5.1.9-0+deb12u1` (Debian 12, `libmp3lame`, mono `-ac 1`, `16000 Hz` `-ar 16000`, `64 kbps` `-b:a 64k`).
- **Executable script:** Run `bash scripts/fetch_and_prepare_clips.sh` to re-download and re-trim both clips directly from Internet Archive. Both tested `.mp3` files are bundled in `audio/` so reviewers can test offline immediately.
- **Why re-encoded MP3 hashes can differ:** Even with identical source URLs and `-ss`/`-t` parameters, lossy MP3 transcoding embeds encoder-version tags (LAME/Lavf metadata headers) and can differ by a few framing bytes across `ffmpeg`/`libmp3lame` builds or remote HTTP seek keyframe boundaries. The SHA-256 digests above correspond strictly to the bundled `audio/*.mp3` files.
