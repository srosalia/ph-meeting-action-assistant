"use client";

import React, { useEffect, useRef, useState } from "react";
import type { MeetingBundle, MeetingRecord } from "@/lib/backend";

function formatHms(totalSec: number): string {
  const s = Math.max(0, totalSec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = (s % 60).toFixed(1).padStart(4, "0");
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${sec}`;
}

export default function HomePage() {
  const [meetings, setMeetings] = useState<MeetingRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [bundle, setBundle] = useState<MeetingBundle | null>(null);
  const [title, setTitle] = useState("");
  const [offsetSec, setOffsetSec] = useState("0");
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeSeek, setActiveSeek] = useState<number | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  async function refreshList() {
    const res = await fetch("/api/meetings", { cache: "no-store" });
    if (res.ok) {
      const data = await res.json();
      setMeetings(data.meetings || []);
      if (!selectedId && data.meetings?.length > 0) {
        setSelectedId(data.meetings[0].id);
      }
    }
  }

  async function refreshBundle(id: string) {
    const res = await fetch(`/api/meetings/${id}`, { cache: "no-store" });
    if (res.ok) {
      const data: MeetingBundle = await res.json();
      setBundle(data);
    }
  }

  useEffect(() => {
    refreshList();
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    refreshBundle(selectedId);
    const timer = setInterval(() => {
      refreshBundle(selectedId);
      refreshList();
    }, 2500);
    return () => clearInterval(timer);
  }, [selectedId]);

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) {
      setError("Please select an audio file (.mp3, .wav, .m4a).");
      return;
    }
    setUploading(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("title", title.trim() || file.name);
      fd.append("original_offset_sec", offsetSec || "0");
      const res = await fetch("/api/meetings", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Upload failed");
      setSelectedId(data.meeting.id);
      setBundle(data);
      setTitle("");
      setFile(null);
      await refreshList();
    } catch (err) {
      setError(String(err));
    } finally {
      setUploading(false);
    }
  }

  async function handleRetry(meeting: MeetingRecord) {
    const reprocess = meeting.status === "ready";
    if (reprocess && !window.confirm("Reprocess locally on this server? Changed actions will need a new review.")) return;
    setError(null);
    try {
      const suffix = reprocess ? "?action=reprocess" : "";
      const res = await fetch(`/api/meetings/${meeting.id}/retry${suffix}`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Could not start processing");
      setBundle(data);
      await refreshList();
    } catch (err) {
      setError(String(err));
    }
  }

  async function handleReview(actionId: string, reviewStatus: "confirmed" | "dismissed" | "unreviewed") {
    const res = await fetch(`/api/actions/${actionId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ review_status: reviewStatus }),
    });
    if (res.ok && selectedId) {
      await refreshBundle(selectedId);
    }
  }

  function seekToClipTime(clipStartSec: number) {
    setActiveSeek(clipStartSec);
    const audio = audioRef.current;
    if (!audio) return;
    audio.currentTime = Math.max(0, clipStartSec);
    audio.play().catch(() => {});
  }

  const offset = bundle?.meeting.original_offset_sec ?? 0;
  const canStartAttempt = bundle?.meeting.status === "failed" || bundle?.meeting.status === "ready";

  return (
    <main>
      <h1>Philippine Meeting &amp; Action Assistant</h1>
      <p className="muted">
        Upload an official recording. Background transcription runs asynchronously while you review grounded summary
        bullets, decisions, and action items with click-to-seek audio evidence.
      </p>

      <section className="card">
        <h2>Upload Recording</h2>
        <p id="upload-mode" className="processing-note">
          <strong>Local processing.</strong> This server stores the audio and transcript, transcribes
          the recording and extracts actions. The web app does not send meeting data to OpenAI.
        </p>
        <form onSubmit={handleUpload} className="row" aria-describedby="upload-mode">
          <input
            type="text"
            placeholder="Meeting title (optional)"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            style={{ minWidth: 240 }}
          />
          <input
            type="number"
            min="0"
            step="1"
            value={offsetSec}
            onChange={(e) => setOffsetSec(e.target.value)}
            title="Original recording start offset in seconds (e.g. 1440 for 00:24:00)"
            style={{ width: 150 }}
            placeholder="Offset (sec)"
          />
          <input
            type="file"
            accept="audio/*,.mp3,.wav,.m4a,.webm"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
          />
          <button type="submit" className="primary" disabled={uploading}>
            {uploading ? "Uploading..." : "Upload & Transcribe"}
          </button>
        </form>
        {error && <p style={{ color: "#b91c1c", marginTop: 8 }}>{error}</p>}
      </section>

      <div className="grid">
        <aside className="card">
          <h2>Recordings</h2>
          {meetings.length === 0 && <p className="muted">No recordings uploaded yet.</p>}
          {meetings.map((m) => (
            <div
              key={m.id}
              onClick={() => setSelectedId(m.id)}
              style={{
                padding: "10px",
                borderRadius: 8,
                cursor: "pointer",
                marginBottom: 8,
                border: selectedId === m.id ? "2px solid var(--accent)" : "1px solid var(--border)",
              }}
            >
              <div style={{ fontWeight: 600, fontSize: "0.92rem" }}>{m.title}</div>
              <div className="row" style={{ justifyContent: "space-between", marginTop: 4 }}>
                <span className={`badge status-${m.status}`}>{m.status}</span>
                <span className="muted">Attempt {m.attempt_count}</span>
              </div>
            </div>
          ))}
        </aside>

        <section>
          {!bundle ? (
            <div className="card">
              <p className="muted">Select or upload a recording to inspect its transcript and extracted items.</p>
            </div>
          ) : (
            <>
              <div className="card">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <div>
                    <h2 style={{ marginBottom: 4 }}>{bundle.meeting.title}</h2>
                    <span className="muted">
                      File: {bundle.meeting.audio_filename} · Offset: {formatHms(offset)} · Language:{" "}
                      {bundle.meeting.detected_language || "pending"}
                    </span>
                  </div>
                  <div className="row">
                    <span className={`badge status-${bundle.meeting.status}`}>{bundle.meeting.status}</span>
                    {canStartAttempt && (
                      <button type="button" aria-describedby="retry-mode" onClick={() => handleRetry(bundle.meeting)}>
                        {bundle.meeting.status === "failed" ? "Retry Job" : "Reprocess recording"}
                      </button>
                    )}
                  </div>
                </div>
                {canStartAttempt && (
                  <p id="retry-mode" className="processing-note">
                    <strong>Local processing.</strong> Running this recording again keeps the audio
                    and transcript on this server. No meeting data goes to OpenAI.
                  </p>
                )}
                {bundle.meeting.status !== "ready" && bundle.segments.length > 0 && (
                  <p className="muted" role="status">
                    {bundle.meeting.duration_sec !== null
                      ? "Showing the last completed transcript and review while this attempt is unresolved."
                      : "Transcript preview only. Extraction has not completed."}
                  </p>
                )}
                {bundle.meeting.error_message && (
                  <p style={{ color: "#b91c1c", marginTop: 8 }}>Error: {bundle.meeting.error_message}</p>
                )}
                <div style={{ marginTop: 14 }}>
                  <audio
                    ref={audioRef}
                    controls
                    preload="metadata"
                    src={`/api/meetings/${bundle.meeting.id}/audio`}
                    style={{ width: "100%" }}
                  />
                  {activeSeek !== null && (
                    <div className="muted" style={{ marginTop: 4 }}>
                      Seeked to clip {formatHms(activeSeek)} (original recording {formatHms(activeSeek + offset)})
                    </div>
                  )}
                </div>
              </div>

              <div className="card">
                <h2>Summary</h2>
                {bundle.summary_bullets.length === 0 ? (
                  <p className="muted">Summary will appear once processing finishes.</p>
                ) : (
                  <ul style={{ paddingLeft: 18, margin: 0 }}>
                    {bundle.summary_bullets.map((b) => (
                      <li key={b.id} style={{ marginBottom: 8 }}>
                        <div>{b.text}</div>
                        <button
                          type="button"
                          className="evidence-btn"
                          data-clip-start={b.start_sec}
                          onClick={() => seekToClipTime(b.start_sec)}
                        >
                          Play evidence · Clip {formatHms(b.start_sec)} (Orig {formatHms(b.start_sec + offset)})
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="card">
                <h2>Explicit Decisions ({bundle.decisions.length})</h2>
                {bundle.decisions.length === 0 ? (
                  <p className="muted">No explicit decisions extracted.</p>
                ) : (
                  bundle.decisions.map((d) => (
                    <div key={d.id} className="action-card action-confirmed">
                      <div style={{ fontWeight: 600 }}>{d.statement}</div>
                      <div className="quote">&ldquo;{d.quote}&rdquo;</div>
                      <button
                        type="button"
                        className="evidence-btn"
                        data-clip-start={d.start_sec}
                        onClick={() => seekToClipTime(d.start_sec)}
                      >
                        Seek to {formatHms(d.start_sec)} (Orig {formatHms(d.start_sec + offset)}) ·{" "}
                        {d.supporting_segment_ids.join(", ")}
                      </button>
                    </div>
                  ))
                )}
              </div>

              <div className="card">
                <h2>Proposed Action Items ({bundle.action_items.length})</h2>
                {bundle.action_items.length === 0 ? (
                  <p className="muted">No explicit action items extracted from this recording.</p>
                ) : (
                  bundle.action_items.map((a) => (
                    <div
                      key={a.id}
                      className={`action-card action-${a.review_status}`}
                      data-review-status={a.review_status}
                    >
                      <div className="row" style={{ justifyContent: "space-between" }}>
                        <strong className="task-title">{a.task}</strong>
                        <span className="badge" data-review-status={a.review_status}>
                          {a.review_status}
                        </span>
                      </div>
                      <div className="muted" style={{ marginTop: 4 }}>
                        Assignee: <strong>{a.assignee ?? "Unassigned (null)"}</strong> · Deadline:{" "}
                        <strong>{a.deadline ?? "Not stated (null)"}</strong>
                      </div>
                      <div className="quote">&ldquo;{a.quote}&rdquo;</div>
                      <div className="row" style={{ marginTop: 8 }}>
                        <button
                          type="button"
                          className="evidence-btn"
                          data-clip-start={a.start_sec}
                          style={{ marginTop: 0 }}
                          onClick={() => seekToClipTime(a.start_sec)}
                        >
                          Seek to {formatHms(a.start_sec)} (Orig {formatHms(a.start_sec + offset)})
                        </button>
                        <button
                          type="button"
                          className="confirm"
                          onClick={() => handleReview(a.id, "confirmed")}
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          className="dismiss"
                          onClick={() => handleReview(a.id, "dismissed")}
                        >
                          Dismiss
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>

              <div className="card">
                <h2>Transcript ({bundle.segments.length} segments)</h2>
                {bundle.segments.map((s) => (
                  <div
                    key={s.id}
                    onClick={() => seekToClipTime(s.start_sec)}
                    style={{ padding: "6px 8px", borderBottom: "1px solid var(--border)", cursor: "pointer" }}
                  >
                    <span className="muted" style={{ marginRight: 8 }}>
                      [{formatHms(s.start_sec)}] {s.speaker}:
                    </span>
                    <span>{s.text}</span>
                  </div>
                ))}
              </div>
            </>
          )}
        </section>
      </div>
    </main>
  );
}
